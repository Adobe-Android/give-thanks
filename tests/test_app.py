from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("HOST_PIN", "4321")
    db_path = tmp_path / "test_give_thanks.db"
    app = create_app(db_path=db_path)
    return TestClient(app)


def test_pages_and_qr_render(client: TestClient) -> None:
    for path in ("/", "/play", "/host", "/display"):
        res = client.get(path)
        assert res.status_code == 200
        assert "Give Thanks" in res.text

    qr_res = client.get("/api/qr?target=submit")
    assert qr_res.status_code == 200
    assert qr_res.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in qr_res.text


def test_submission_uniqueness_and_validation(client: TestClient) -> None:
    res1 = client.post("/api/submissions", json={"name": "Alice", "answer": "My dog Maple"})
    assert res1.status_code == 201
    assert res1.json()["name"] == "Alice"

    # Case-insensitive & whitespace-normalized duplicate rejected
    dup = client.post("/api/submissions", json={"name": "  alice  ", "answer": "Pumpkin pie"})
    assert dup.status_code == 409

    # Whitespace-only rejected
    blank = client.post("/api/submissions", json={"name": "   ", "answer": "Family"})
    assert blank.status_code == 422


def test_host_auth_and_submission_deletion(client: TestClient) -> None:
    # Unauthenticated host calls rejected
    assert client.get("/api/host/submissions").status_code == 401
    assert client.post("/api/host/start").status_code == 401

    # Wrong PIN fails
    assert client.post("/api/host/login", json={"pin": "0000"}).status_code == 401

    # Correct PIN succeeds and sets cookie
    login = client.post("/api/host/login", json={"pin": "4321"})
    assert login.status_code == 200
    assert login.json()["authenticated"] is True

    sub = client.post("/api/submissions", json={"name": "Bob", "answer": "Coffee"}).json()
    listed = client.get("/api/host/submissions")
    assert listed.status_code == 200
    assert len(listed.json()["submissions"]) == 1

    deleted = client.delete(f"/api/host/submissions/{sub['id']}")
    assert deleted.status_code == 200
    assert client.get("/api/host/submissions").json()["submissions"] == []


def test_full_game_flow_and_author_zero_points_scoring(client: TestClient) -> None:
    s1 = client.post("/api/submissions", json={"name": "Alice", "answer": "Warm sourdough"}).json()
    s2 = client.post("/api/submissions", json={"name": "Bob", "answer": "Evening walks"}).json()
    s3 = client.post("/api/submissions", json={"name": "Cara", "answer": "Board games"}).json()

    host_headers = {"X-Host-Pin": "4321"}

    # Start game
    start = client.post("/api/host/start", headers=host_headers)
    assert start.status_code == 200
    state = start.json()["state"]
    assert state["phase"] == "voting"
    assert state["total_rounds"] == 3
    assert state["reveal"] is None

    # Submissions locked while game is active
    locked = client.post("/api/submissions", json={"name": "Dan", "answer": "Pie"})
    assert locked.status_code == 409

    # Map answer -> author id so we know who wrote each round
    answer_to_id = {
        "Warm sourdough": s1["id"],
        "Evening walks": s2["id"],
        "Board games": s3["id"],
    }
    all_ids = [s1["id"], s2["id"], s3["id"]]

    # Round 1 voting: everyone votes for the actual author (including the author themselves).
    # Must advance directly to Round 2 voting WITHOUT revealing Round 1's author or scores!
    r1_answer = state["current_round"]["answer"]
    r1_author = answer_to_id[r1_answer]

    for idx, voter_id in enumerate(all_ids):
        res = client.post("/api/votes", json={"voter_id": voter_id, "guessed_id": r1_author})
        assert res.status_code == 200
        if idx < len(all_ids) - 1:
            assert res.json()["auto_advanced"] is False
            assert res.json()["auto_revealed"] is False
        else:
            assert res.json()["auto_advanced"] is True
            assert res.json()["auto_revealed"] is False
            next_state = res.json()["state"]
            assert next_state["phase"] == "voting"
            assert next_state["current_round"]["round_number"] == 2
            assert next_state["reveal"] is None
            # Scores stay hidden (0) throughout voting so nothing leaks earlier answers
            assert all(row["score"] == 0 for row in next_state["leaderboard"])

    # Round 2 voting: host skips early with partial votes -> advances to Round 3 voting (still no reveal)
    early_skip = client.post("/api/host/reveal", headers=host_headers)
    assert early_skip.status_code == 200
    r3_state = early_skip.json()["state"]
    assert r3_state["phase"] == "voting"
    assert r3_state["current_round"]["round_number"] == 3
    assert r3_state["reveal"] is None

    # Round 3 voting (final note): once everyone votes, transitions to end-of-game reveal starting at Note #1
    r3_answer = r3_state["current_round"]["answer"]
    r3_author = answer_to_id[r3_answer]
    for idx, voter_id in enumerate(all_ids):
        res = client.post("/api/votes", json={"voter_id": voter_id, "guessed_id": r3_author})
        assert res.status_code == 200
        if idx < len(all_ids) - 1:
            assert res.json()["auto_revealed"] is False
        else:
            assert res.json()["auto_advanced"] is True
            assert res.json()["auto_revealed"] is True
            rev1 = res.json()["state"]
            assert rev1["phase"] == "reveal"
            assert rev1["current_round"]["round_number"] == 1
            assert rev1["reveal"]["author_id"] == r1_author
            assert rev1["reveal"]["correct_count"] == 2
            scores = {row["id"]: row["score"] for row in rev1["leaderboard"]}
            # Author must receive 0 points even though they guessed themselves
            assert scores[r1_author] == 0
            for other_id in all_ids:
                if other_id != r1_author:
                    assert scores[other_id] == 1

    # Step through remaining reveals (2 -> 3 -> finished)
    rev2 = client.post("/api/host/next", headers=host_headers)
    assert rev2.status_code == 200
    assert rev2.json()["state"]["phase"] == "reveal"
    assert rev2.json()["state"]["current_round"]["round_number"] == 2

    rev3 = client.post("/api/host/next", headers=host_headers)
    assert rev3.status_code == 200
    assert rev3.json()["state"]["phase"] == "reveal"
    assert rev3.json()["state"]["current_round"]["round_number"] == 3

    finished = client.post("/api/host/next", headers=host_headers)
    assert finished.status_code == 200
    fin_state = finished.json()["state"]
    assert fin_state["phase"] == "finished"
    assert len(fin_state["summary"]) == 3

    # Reset keeping submissions returns to lobby with submissions intact
    reset = client.post("/api/host/reset", json={"clear_submissions": False}, headers=host_headers)
    assert reset.status_code == 200
    assert reset.json()["state"]["phase"] == "lobby"
    assert reset.json()["state"]["submission_count"] == 3


def test_websocket_broadcast_waits_for_all_players_before_advancing(client: TestClient) -> None:
    s1 = client.post("/api/submissions", json={"name": "Alice", "answer": "A1"}).json()
    s2 = client.post("/api/submissions", json={"name": "Bob", "answer": "A2"}).json()
    s3 = client.post("/api/submissions", json={"name": "Cara", "answer": "A3"}).json()

    host_headers = {"X-Host-Pin": "4321"}

    # Even if only Alice and Bob are connected on /play, the round must wait for all 3 players
    with client.websocket_connect(f"/ws?player_id={s1['id']}") as ws1, client.websocket_connect(
        f"/ws?player_id={s2['id']}"
    ) as ws2:
        msg1 = ws1.receive_json()
        assert msg1["type"] == "state"
        msg2 = ws2.receive_json()
        assert set(msg2["data"]["connected_player_ids"]) == {s1["id"], s2["id"]}
        # Drain ws1's broadcast from ws2 connecting
        ws1.receive_json()

        client.post("/api/host/start", headers=host_headers)
        started = ws1.receive_json()
        assert started["data"]["phase"] == "voting"
        assert started["data"]["current_round"]["expected_votes"] == 3
        assert started["data"]["current_round"]["round_number"] == 1
        ws2.receive_json()

        # Alice and Bob vote — should NOT advance yet because Cara hasn't voted
        client.post("/api/votes", json={"voter_id": s1["id"], "guessed_id": s2["id"]})
        ws1.receive_json()
        ws2.receive_json()

        res2 = client.post("/api/votes", json={"voter_id": s2["id"], "guessed_id": s1["id"]})
        assert res2.json()["auto_advanced"] is False
        still_voting = ws1.receive_json()
        assert still_voting["data"]["phase"] == "voting"
        assert still_voting["data"]["current_round"]["round_number"] == 1
        assert still_voting["data"]["reveal"] is None
        ws2.receive_json()

        # Once Cara (the final player) votes on note 1, auto-advances to note 2 voting (still no reveal)
        res3 = client.post("/api/votes", json={"voter_id": s3["id"], "guessed_id": s1["id"]})
        assert res3.json()["auto_advanced"] is True
        assert res3.json()["auto_revealed"] is False

        advanced = ws1.receive_json()
        assert advanced["data"]["phase"] == "voting"
        assert advanced["data"]["current_round"]["round_number"] == 2
        assert advanced["data"]["reveal"] is None


def test_best_disguise_tie_breaker_and_shared_ranks(client: TestClient) -> None:
    engine = client.app.state.engine
    db = client.app.state.db

    s1 = db.create_submission("Alice", "Note A")
    s2 = db.create_submission("Bob", "Note B")
    s3 = db.create_submission("Cara", "Note C")

    # Controlled round order: Alice (r0), Bob (r1), Cara (r2)
    db.update_game_state(phase="voting", round_order=[s1["id"], s2["id"], s3["id"]], current_round_index=0)

    # Round 0 (Alice's note): Bob misses (fooled Alice +1), Cara misses (fooled Alice +1) -> Alice fooled=2
    db.upsert_vote(round_index=0, submission_id=s1["id"], voter_submission_id=s1["id"], guessed_submission_id=s2["id"])
    db.upsert_vote(round_index=0, submission_id=s1["id"], voter_submission_id=s2["id"], guessed_submission_id=s3["id"])
    db.upsert_vote(round_index=0, submission_id=s1["id"], voter_submission_id=s3["id"], guessed_submission_id=s2["id"])

    # Round 1 (Bob's note): Alice guesses Bob (+1), Cara misses (fooled Bob +1) -> Bob fooled=1
    db.upsert_vote(round_index=1, submission_id=s2["id"], voter_submission_id=s1["id"], guessed_submission_id=s2["id"])
    db.upsert_vote(round_index=1, submission_id=s2["id"], voter_submission_id=s2["id"], guessed_submission_id=s1["id"])
    db.upsert_vote(round_index=1, submission_id=s2["id"], voter_submission_id=s3["id"], guessed_submission_id=s1["id"])

    # Round 2 (Cara's note): Bob guesses Cara (+1), Alice misses (fooled Cara +1) -> Cara fooled=1
    db.upsert_vote(round_index=2, submission_id=s3["id"], voter_submission_id=s1["id"], guessed_submission_id=s2["id"])
    db.upsert_vote(round_index=2, submission_id=s3["id"], voter_submission_id=s2["id"], guessed_submission_id=s3["id"])
    db.upsert_vote(round_index=2, submission_id=s3["id"], voter_submission_id=s3["id"], guessed_submission_id=s1["id"])

    board = engine.compute_leaderboard(db.list_submissions(), db.get_all_votes())
    # Alice and Bob both have 1 pt, but Alice fooled 2 guests vs Bob's 1 -> Alice #1, Bob #2, Cara #3 (0 pts)
    assert [(r["name"], r["score"], r["fooled"], r["rank"]) for r in board] == [
        ("Alice", 1, 2, 1),
        ("Bob", 1, 1, 2),
        ("Cara", 0, 1, 3),
    ]

    # If Alice and Bob have identical score AND identical fooled count, they share rank #1
    db.upsert_vote(round_index=0, submission_id=s1["id"], voter_submission_id=s3["id"], guessed_submission_id=s1["id"])
    # Now: Alice score=1 fooled=1, Bob score=1 fooled=1, Cara score=1 fooled=1 -> all share rank #1
    tied_board = engine.compute_leaderboard(db.list_submissions(), db.get_all_votes())
    assert [(r["name"], r["score"], r["fooled"], r["rank"]) for r in tied_board] == [
        ("Alice", 1, 1, 1),
        ("Bob", 1, 1, 1),
        ("Cara", 1, 1, 1),
    ]
