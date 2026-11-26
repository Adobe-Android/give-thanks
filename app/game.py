from __future__ import annotations

import random
from typing import Any

from app.db import Database


class GameError(ValueError):
    """Raised on invalid game state transitions or inputs."""


class GameEngine:
    def __init__(self, db: Database) -> None:
        self.db = db

    def start_game(self, *, shuffle: bool = True) -> dict[str, Any]:
        submissions = self.db.list_submissions()
        if len(submissions) < 2:
            raise GameError("At least 2 submissions are required to start the game.")

        order = [s["id"] for s in submissions]
        if shuffle:
            random.shuffle(order)

        self.db.clear_votes()
        return self.db.update_game_state(
            phase="voting",
            round_order=order,
            current_round_index=0,
        )

    def submit_vote(
        self,
        *,
        voter_submission_id: int,
        guessed_submission_id: int,
        connected_player_ids: set[int] | None = None,
    ) -> dict[str, Any]:
        state = self.db.get_game_state()
        if state["phase"] != "voting":
            raise GameError("Voting is not currently open.")

        round_index = state["current_round_index"]
        round_order = state["round_order"]
        if round_index < 0 or round_index >= len(round_order):
            raise GameError("Invalid active round.")

        submissions = self.db.list_submissions()
        valid_ids = {s["id"] for s in submissions}
        if voter_submission_id not in valid_ids:
            raise GameError("Unknown player.")
        if guessed_submission_id not in valid_ids:
            raise GameError("Unknown choice.")

        current_submission_id = round_order[round_index]
        vote = self.db.upsert_vote(
            round_index=round_index,
            submission_id=current_submission_id,
            voter_submission_id=voter_submission_id,
            guessed_submission_id=guessed_submission_id,
        )

        # Once every player has voted on this note, automatically advance to the next note
        # without revealing who wrote it (preventing process-of-elimination). After the final
        # note is voted on, transition to the end-of-game reveal phase starting at note #1.
        votes = self.db.get_votes_for_round(round_index)
        voted_ids = {v["voter_submission_id"] for v in votes}

        auto_advanced = False
        if valid_ids and valid_ids.issubset(voted_ids):
            next_index = round_index + 1
            if next_index < len(round_order):
                self.db.update_game_state(
                    phase="voting",
                    round_order=round_order,
                    current_round_index=next_index,
                )
            else:
                self.db.update_game_state(
                    phase="reveal",
                    round_order=round_order,
                    current_round_index=0,
                )
            auto_advanced = True

        return {
            "vote": vote,
            "auto_advanced": auto_advanced,
            "auto_revealed": auto_advanced and (round_index + 1 >= len(round_order)),
        }

    def reveal_round(self) -> dict[str, Any]:
        """Advance early during voting (e.g. if a player dropped out).

        If more notes remain to be voted on, moves to the next voting round without
        revealing the author. On the final voting round, begins the end-of-game reveal
        phase starting from round 1.
        """
        state = self.db.get_game_state()
        if state["phase"] != "voting":
            raise GameError("Can only advance early during the voting phase.")
        next_index = state["current_round_index"] + 1
        if next_index < len(state["round_order"]):
            return self.db.update_game_state(
                phase="voting",
                round_order=state["round_order"],
                current_round_index=next_index,
            )
        return self.db.update_game_state(
            phase="reveal",
            round_order=state["round_order"],
            current_round_index=0,
        )

    def next_round(self) -> dict[str, Any]:
        state = self.db.get_game_state()
        if state["phase"] == "voting":
            return self.reveal_round()
        if state["phase"] != "reveal":
            raise GameError("Game is not currently active.")

        next_index = state["current_round_index"] + 1
        if next_index >= len(state["round_order"]):
            return self.db.update_game_state(
                phase="finished",
                round_order=state["round_order"],
                current_round_index=state["current_round_index"],
            )

        return self.db.update_game_state(
            phase="reveal",
            round_order=state["round_order"],
            current_round_index=next_index,
        )

    def reset_game(self, *, clear_submissions: bool = False) -> dict[str, Any]:
        if clear_submissions:
            self.db.clear_all_data()
            return self.db.get_game_state()

        self.db.clear_votes()
        return self.db.update_game_state(
            phase="lobby",
            round_order=[],
            current_round_index=0,
        )

    def compute_leaderboard(
        self,
        submissions: list[dict[str, Any]],
        all_votes: list[dict[str, Any]],
        *,
        include_round_index: int | None = None,
    ) -> list[dict[str, Any]]:
        """Compute scores and tie-breakers for every player.

        Scoring:
        - +1 point per correct guess (the author of a submission earns 0 points on their own round).
        - Tie-breaker ("Best Disguise"): more guests fooled on your own round (wrong guesses by
          other players when your note was up). If still tied on both score and fooled_count,
          players share the same rank (standard competition ranking: 1, 1, 3...).
        """
        scores: dict[int, int] = {s["id"]: 0 for s in submissions}
        correct_counts: dict[int, int] = {s["id"]: 0 for s in submissions}
        fooled_counts: dict[int, int] = {s["id"]: 0 for s in submissions}

        for vote in all_votes:
            if include_round_index is not None and vote["round_index"] > include_round_index:
                continue
            voter_id = vote["voter_submission_id"]
            actual_id = vote["submission_id"]
            guessed_id = vote["guessed_submission_id"]
            if voter_id == actual_id:
                continue
            if guessed_id == actual_id:
                if voter_id in scores:
                    scores[voter_id] += 1
                    correct_counts[voter_id] += 1
            else:
                if actual_id in fooled_counts:
                    fooled_counts[actual_id] += 1

        board = [
            {
                "id": s["id"],
                "name": s["name"],
                "score": scores[s["id"]],
                "correct": correct_counts[s["id"]],
                "fooled": fooled_counts[s["id"]],
            }
            for s in submissions
        ]
        board.sort(key=lambda item: (-item["score"], -item["fooled"], item["name"].lower()))

        # Assign standard competition ranks (ties on both score & fooled share rank)
        prev_key: tuple[int, int] | None = None
        current_rank = 1
        for idx, entry in enumerate(board):
            key = (entry["score"], entry["fooled"])
            if prev_key is not None and key != prev_key:
                current_rank = idx + 1
            entry["rank"] = current_rank
            prev_key = key

        return board

    def build_public_state(self, *, connected_player_ids: set[int] | None = None) -> dict[str, Any]:
        """Build a sanitized game state snapshot safe for all clients (phones, TV, host)."""
        submissions = self.db.list_submissions()
        state = self.db.get_game_state()
        phase = state["phase"]
        round_order: list[int] = state["round_order"]
        round_index: int = state["current_round_index"]

        by_id = {s["id"]: s for s in submissions}
        connected = sorted(pid for pid in (connected_player_ids or set()) if pid in by_id)

        players = [
            {
                "id": s["id"],
                "name": s["name"],
                "connected": s["id"] in connected,
            }
            for s in sorted(submissions, key=lambda item: item["name"].lower())
        ]

        all_votes = self.db.get_all_votes()
        # Hold all scores at 0 during voting so nothing leaks earlier answers via score changes;
        # tally points progressively as each round is revealed at the end.
        if phase == "reveal":
            leaderboard = self.compute_leaderboard(submissions, all_votes, include_round_index=round_index)
        elif phase == "finished":
            leaderboard = self.compute_leaderboard(submissions, all_votes, include_round_index=None)
        else:
            leaderboard = self.compute_leaderboard(submissions, [], include_round_index=-1)

        payload: dict[str, Any] = {
            "phase": phase,
            "total_rounds": len(round_order),
            "current_round_index": round_index,
            "submission_count": len(submissions),
            "players": players,
            "connected_player_ids": connected,
            "leaderboard": leaderboard,
            "current_round": None,
            "reveal": None,
            "summary": None,
        }

        if phase in ("voting", "reveal") and 0 <= round_index < len(round_order):
            current_sub_id = round_order[round_index]
            current_sub = by_id.get(current_sub_id)
            round_votes = self.db.get_votes_for_round(round_index)
            voted_player_ids = [v["voter_submission_id"] for v in round_votes]
            expected_count = len(submissions)

            if current_sub is not None:
                payload["current_round"] = {
                    "round_number": round_index + 1,
                    "total_rounds": len(round_order),
                    "answer": current_sub["answer"],
                    "voted_player_ids": voted_player_ids,
                    "votes_cast": len(voted_player_ids),
                    "expected_votes": expected_count,
                }

                if phase == "reveal":
                    guesses = []
                    for v in round_votes:
                        voter = by_id.get(v["voter_submission_id"])
                        guessed = by_id.get(v["guessed_submission_id"])
                        if not voter or not guessed:
                            continue
                        is_author = v["voter_submission_id"] == current_sub_id
                        is_correct = (not is_author) and (v["guessed_submission_id"] == current_sub_id)
                        guesses.append(
                            {
                                "voter_id": voter["id"],
                                "voter_name": voter["name"],
                                "guessed_id": guessed["id"],
                                "guessed_name": guessed["name"],
                                "is_author": is_author,
                                "is_correct": is_correct,
                                "points_earned": 1 if is_correct else 0,
                            }
                        )

                    payload["reveal"] = {
                        "author_id": current_sub["id"],
                        "author_name": current_sub["name"],
                        "answer": current_sub["answer"],
                        "guesses": guesses,
                        "correct_count": sum(1 for g in guesses if g["is_correct"]),
                    }

        if phase == "finished":
            summary = []
            for idx, sub_id in enumerate(round_order):
                sub = by_id.get(sub_id)
                if sub:
                    summary.append(
                        {
                            "round_number": idx + 1,
                            "author_id": sub["id"],
                            "author_name": sub["name"],
                            "answer": sub["answer"],
                        }
                    )
            payload["summary"] = summary

        return payload
