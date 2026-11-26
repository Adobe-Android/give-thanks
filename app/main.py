from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.config import get_host_pin, resolve_public_base_url
from app.db import Database, DuplicateNameError
from app.game import GameEngine, GameError
from app.qr import generate_qr_svg
from app.ws import ConnectionManager

APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"


class SubmissionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    answer: str = Field(..., min_length=1, max_length=400)


class VoteRequest(BaseModel):
    voter_id: int
    guessed_id: int


class HostPinRequest(BaseModel):
    pin: str = Field(..., min_length=1, max_length=64)


class ResetGameRequest(BaseModel):
    clear_submissions: bool = False


def create_app(db_path: Path | None = None) -> FastAPI:
    app = FastAPI(title="Give Thanks", version="1.0.0")
    db = Database(db_path=db_path)
    engine = GameEngine(db)
    ws_manager = ConnectionManager()

    app.state.db = db
    app.state.engine = engine
    app.state.ws_manager = ws_manager

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    def verify_host_pin(
        x_host_pin: str | None = Header(default=None),
        host_pin_cookie: str | None = None,
    ) -> None:
        expected = get_host_pin()
        candidate = (x_host_pin or host_pin_cookie or "").strip()
        if not candidate or not secrets.compare_digest(candidate, expected):
            raise HTTPException(status_code=401, detail="Invalid host PIN.")

    def require_host(request: Request, x_host_pin: str | None = Header(default=None)) -> None:
        verify_host_pin(x_host_pin=x_host_pin, host_pin_cookie=request.cookies.get("host_pin"))

    async def broadcast_state() -> dict[str, Any]:
        snapshot = engine.build_public_state(connected_player_ids=ws_manager.connected_player_ids())
        await ws_manager.broadcast({"type": "state", "data": snapshot})
        return snapshot

    # --- HTML Pages ---

    @app.get("/", response_class=HTMLResponse)
    async def submit_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "submit.html")

    @app.get("/play", response_class=HTMLResponse)
    async def play_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "play.html")

    @app.get("/host", response_class=HTMLResponse)
    async def host_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "host.html")

    @app.get("/display", response_class=HTMLResponse)
    async def display_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "display.html")

    # --- Public API ---

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/share-info")
    async def share_info(request: Request) -> dict[str, str]:
        base = resolve_public_base_url(str(request.base_url))
        return {
            "base_url": base,
            "submit_url": f"{base}/",
            "play_url": f"{base}/play",
            "display_url": f"{base}/display",
        }

    @app.get("/api/qr")
    async def qr_code(
        request: Request,
        target: str = Query(default="submit", pattern="^(submit|play|display)$"),
    ) -> Response:
        base = resolve_public_base_url(str(request.base_url))
        path_map = {"submit": "/", "play": "/play", "display": "/display"}
        url = f"{base}{path_map[target]}"
        svg = generate_qr_svg(url)
        return Response(content=svg, media_type="image/svg+xml")

    @app.get("/api/state")
    async def get_state() -> dict[str, Any]:
        return engine.build_public_state(connected_player_ids=ws_manager.connected_player_ids())

    @app.post("/api/submissions", status_code=201)
    async def create_submission(body: SubmissionCreate) -> dict[str, Any]:
        state = db.get_game_state()
        if state["phase"] != "lobby":
            raise HTTPException(
                status_code=409,
                detail="The game has already started! Ask the host to reset to lobby to add more answers.",
            )

        clean_name = " ".join(body.name.strip().split())
        clean_answer = body.answer.strip()
        if not clean_name:
            raise HTTPException(status_code=422, detail="Please enter your name.")
        if not clean_answer:
            raise HTTPException(status_code=422, detail="Please share what you are thankful for.")

        try:
            created = db.create_submission(clean_name, clean_answer)
        except DuplicateNameError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        await broadcast_state()
        return {
            "id": created["id"],
            "name": created["name"],
            "created_at": created["created_at"],
        }

    @app.post("/api/votes")
    async def submit_vote(body: VoteRequest) -> dict[str, Any]:
        try:
            result = engine.submit_vote(
                voter_submission_id=body.voter_id,
                guessed_submission_id=body.guessed_id,
                connected_player_ids=ws_manager.connected_player_ids(),
            )
        except GameError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        snapshot = await broadcast_state()
        return {
            "ok": True,
            "auto_advanced": result["auto_advanced"],
            "auto_revealed": result["auto_revealed"],
            "state": snapshot,
        }

    # --- Host Auth & Controls ---

    @app.post("/api/host/login")
    async def host_login(body: HostPinRequest) -> JSONResponse:
        expected = get_host_pin()
        if not secrets.compare_digest(body.pin.strip(), expected):
            raise HTTPException(status_code=401, detail="Incorrect PIN.")
        response = JSONResponse({"authenticated": True})
        response.set_cookie(
            key="host_pin",
            value=expected,
            httponly=True,
            samesite="lax",
            max_age=60 * 60 * 12,
        )
        return response

    @app.post("/api/host/logout")
    async def host_logout() -> JSONResponse:
        response = JSONResponse({"authenticated": False})
        response.delete_cookie("host_pin")
        return response

    @app.get("/api/host/submissions", dependencies=[Depends(require_host)])
    async def host_list_submissions() -> dict[str, Any]:
        submissions = db.list_submissions()
        return {
            "submissions": [
                {
                    "id": s["id"],
                    "name": s["name"],
                    "answer": s["answer"],
                    "created_at": s["created_at"],
                }
                for s in submissions
            ]
        }

    @app.delete("/api/host/submissions/{submission_id}", dependencies=[Depends(require_host)])
    async def host_delete_submission(submission_id: int) -> dict[str, Any]:
        state = db.get_game_state()
        if state["phase"] != "lobby":
            raise HTTPException(status_code=409, detail="Cannot remove submissions while a game is in progress.")
        deleted = db.delete_submission(submission_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Submission not found.")
        snapshot = await broadcast_state()
        return {"deleted": True, "state": snapshot}

    @app.post("/api/host/start", dependencies=[Depends(require_host)])
    async def host_start_game() -> dict[str, Any]:
        try:
            engine.start_game(shuffle=True)
        except GameError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snapshot = await broadcast_state()
        return {"ok": True, "state": snapshot}

    @app.post("/api/host/reveal", dependencies=[Depends(require_host)])
    async def host_reveal() -> dict[str, Any]:
        try:
            engine.reveal_round()
        except GameError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snapshot = await broadcast_state()
        return {"ok": True, "state": snapshot}

    @app.post("/api/host/next", dependencies=[Depends(require_host)])
    async def host_next() -> dict[str, Any]:
        try:
            engine.next_round()
        except GameError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snapshot = await broadcast_state()
        return {"ok": True, "state": snapshot}

    @app.post("/api/host/reset", dependencies=[Depends(require_host)])
    async def host_reset(body: ResetGameRequest) -> dict[str, Any]:
        engine.reset_game(clear_submissions=body.clear_submissions)
        snapshot = await broadcast_state()
        return {"ok": True, "state": snapshot}

    # --- WebSocket ---

    @app.websocket("/ws")
    async def websocket_endpoint(
        websocket: WebSocket,
        player_id: int | None = Query(default=None),
    ) -> None:
        valid_player_id: int | None = None
        if player_id is not None and db.get_submission(player_id) is not None:
            valid_player_id = player_id

        await ws_manager.connect(websocket, player_id=valid_player_id)
        try:
            if valid_player_id is not None:
                await broadcast_state()
            else:
                snapshot = engine.build_public_state(connected_player_ids=ws_manager.connected_player_ids())
                await websocket.send_json({"type": "state", "data": snapshot})

            while True:
                msg = await websocket.receive_json()
                if not isinstance(msg, dict):
                    continue
                msg_type = msg.get("type")
                if msg_type == "identify":
                    raw_pid = msg.get("player_id")
                    new_pid = int(raw_pid) if isinstance(raw_pid, int) and db.get_submission(raw_pid) else None
                    await ws_manager.set_player_id(websocket, new_pid)
                    await broadcast_state()
                elif msg_type == "ping":
                    await websocket.send_json({"type": "pong"})
        except WebSocketDisconnect:
            await ws_manager.disconnect(websocket)
            await broadcast_state()
        except Exception:
            await ws_manager.disconnect(websocket)
            await broadcast_state()

    return app


app = create_app()
