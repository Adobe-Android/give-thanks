# Give Thanks — Thanksgiving Questionnaire & Guessing Game

A desktop- and mobile-friendly web app for Thanksgiving. Guests scan a QR code or open a link to answer **"What are you most thankful for?"** with their name, and then play a synchronized live guessing game on their phones (with an optional TV/projector display and PIN-protected host controls).

## Features

- **Submission Page (`/`):** Simple mobile-first form collecting each guest's name and what they are most thankful for (1 submission per person, case-insensitive uniqueness).
- **Live Guessing Game (`/play`):** Players pick their name from the submitted list and see one anonymous answer at a time in real time via WebSockets.
  - Everyone votes on every round (including the author, so nobody gives away who wrote it).
  - `+1` point for each correct guess; the author earns `0` points on their own round.
  - **Best Disguise tie-breaker:** Ties in points are broken by how many guests were fooled by your thankful note (with shared ranks if still tied).
  - Auto-advances through every note once all players have voted, holding all author reveals until the very end so nobody can use process of elimination. The host can also skip/advance early anytime.
- **Host Controls (`/host`):** PIN-protected dashboard with shareable URLs & scannable QR codes, submission management, and Start / Reveal / Next / Reset controls.
- **Big-Screen / TV View (`/display`):** Read-only large-typography screen for living-room TVs showing QR codes in the lobby, live vote progress, reveals, and the leaderboard.
- **SQLite Storage:** Zero external database setup (`data/give_thanks.db` with WAL mode).

## Quick Start (Local / Home Wi-Fi)

1. **Create a virtual environment and install dependencies:**

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. **Start the server (accessible on your home Wi-Fi):**

   ```powershell
   $env:HOST_PIN = "1234"
   .\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --reload
   ```

   > **Tip:** `--reload` automatically restarts the server whenever you edit code during local development/testing. Omit `--reload` for production/cloud deployments.

3. **Open the app:**
   - **Host controls:** `http://localhost:8000/host` (enter your `HOST_PIN`)
   - **TV display:** `http://localhost:8000/display`
   - **Guest links & QR codes:** Shown automatically on `/host` and `/display` using your machine's LAN IP so phones on the same Wi-Fi network can scan and join immediately.

   > **Windows Firewall tip:** If phones on your Wi-Fi can't reach the laptop, allow Python/port `8000` on Private networks in Windows Defender Firewall.

## Configuration (Environment Variables)

| Variable | Default | Description |
| --- | --- | --- |
| `HOST_PIN` | `1234` | PIN required to unlock `/host` controls |
| `DB_PATH` | `data/give_thanks.db` | Path to the SQLite database file |
| `PUBLIC_BASE_URL` | *(auto-detected)* | Explicit public URL for QR codes & share links (e.g. `https://thanks.example.com`) |
| `PORT` | `8000` | Server port |

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Deploying to a Cloud Host (Render, Railway, Fly.io)

- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Set `HOST_PIN` to a private passcode and `PUBLIC_BASE_URL` to your deployed URL (e.g., `https://your-app.onrender.com`).
- Mount a persistent volume for `DB_PATH` if you want submissions to survive container restarts.
