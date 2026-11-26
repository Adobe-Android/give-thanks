(() => {
  const phaseBadge = document.getElementById("tv-phase-badge");
  const connDot = document.getElementById("tv-conn-dot");
  const connText = document.getElementById("tv-conn-text");

  const tvLobby = document.getElementById("tv-lobby");
  const tvSubmitUrl = document.getElementById("tv-submit-url");
  const tvPlayUrl = document.getElementById("tv-play-url");
  const tvLobbyCount = document.getElementById("tv-lobby-count");
  const tvLobbyPlayers = document.getElementById("tv-lobby-players");

  const tvVoting = document.getElementById("tv-voting");
  const tvVotingRound = document.getElementById("tv-voting-round");
  const tvVotingCount = document.getElementById("tv-voting-count");
  const tvVotingAnswer = document.getElementById("tv-voting-answer");
  const tvVotingBar = document.getElementById("tv-voting-bar");
  const tvVotingPlayers = document.getElementById("tv-voting-players");

  const tvReveal = document.getElementById("tv-reveal");
  const tvRevealRound = document.getElementById("tv-reveal-round");
  const tvRevealAnswer = document.getElementById("tv-reveal-answer");
  const tvRevealAuthor = document.getElementById("tv-reveal-author");
  const tvRevealGuesses = document.getElementById("tv-reveal-guesses");
  const tvRevealLeaderboard = document.getElementById("tv-reveal-leaderboard");

  const tvFinished = document.getElementById("tv-finished");
  const tvWinnerCallout = document.getElementById("tv-winner-callout");
  const tvFinalLeaderboard = document.getElementById("tv-final-leaderboard");

  let ws = null;
  let reconnectTimer = null;

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  function formatWinnerCallout(board) {
    if (!board || board.length === 0) return "Final Leaderboard";
    const winners = board.filter((e, idx) => (e.rank ?? idx + 1) === 1 && (e.score > 0 || (e.fooled ?? 0) > 0));
    if (winners.length === 0) return "Final Leaderboard — Everyone is tied!";
    if (winners.length === 1) {
      const sameScore = board.filter((e) => e.score === winners[0].score).length > 1;
      return sameScore
        ? `Winner (via Best Disguise tie-breaker): ${winners[0].name}!`
        : `Winner: ${winners[0].name}!`;
    }
    const names = winners.map((w) => w.name).join(" & ");
    return `It's a tie! Co-winners: ${names}!`;
  }

  const MEDALS = { 1: "🥇", 2: "🥈", 3: "🥉" };

  function renderLeaderboard(el, board, { showMedals = false } = {}) {
    el.innerHTML = "";
    board.forEach((entry, idx) => {
      const rank = entry.rank ?? idx + 1;
      const hasPoints = entry.score > 0 || (entry.fooled ?? 0) > 0;
      const podiumClass =
        showMedals && rank <= 3
          ? ` top-${rank}`
          : rank === 1 && hasPoints
            ? " top-1"
            : "";
      const li = document.createElement("li");
      li.className = `leaderboard-item${podiumClass}`;
      li.style.fontSize = "1.15rem";
      const medalHtml =
        showMedals && MEDALS[rank]
          ? `<span class="leaderboard-medal" aria-label="${rank === 1 ? "Gold" : rank === 2 ? "Silver" : "Bronze"} medal">${MEDALS[rank]}</span>`
          : "";
      const fooled = entry.fooled ?? 0;
      const fooledLabel = fooled > 0 ? `<span class="muted" style="font-size: 0.85rem; margin-right: 12px;">${fooled} fooled</span>` : "";
      li.innerHTML = `
        <span class="leaderboard-rank">${medalHtml}#${rank}</span>
        <span class="leaderboard-name">${escapeHtml(entry.name)}</span>
        ${fooledLabel}
        <span class="leaderboard-score">${entry.score} pt${entry.score === 1 ? "" : "s"}</span>
      `;
      el.appendChild(li);
    });
  }

  function render(state) {
    phaseBadge.textContent = state.phase.toUpperCase();
    tvLobby.classList.add("hidden");
    tvVoting.classList.add("hidden");
    tvReveal.classList.add("hidden");
    tvFinished.classList.add("hidden");

    const players = state.players || [];

    if (state.phase === "lobby") {
      tvLobby.classList.remove("hidden");
      tvLobbyCount.textContent = String(players.length);
      tvLobbyPlayers.innerHTML = "";
      if (players.length === 0) {
        tvLobbyPlayers.innerHTML = `<span class="muted">Waiting for the first guest to submit...</span>`;
      } else {
        players.forEach((p) => {
          const chip = document.createElement("span");
          chip.className = "player-chip";
          chip.style.fontSize = "1.1rem";
          chip.innerHTML = `<span class="status-dot ${p.connected ? "" : "offline"}"></span>${escapeHtml(p.name)}`;
          tvLobbyPlayers.appendChild(chip);
        });
      }
      return;
    }

    if (state.phase === "voting" && state.current_round) {
      tvVoting.classList.remove("hidden");
      const r = state.current_round;
      tvVotingRound.textContent = `Round ${r.round_number} of ${r.total_rounds}`;
      tvVotingCount.textContent = `${r.votes_cast} / ${r.expected_votes} voted`;
      tvVotingAnswer.textContent = r.answer;
      const pct = r.expected_votes > 0 ? Math.min(100, Math.round((r.votes_cast / r.expected_votes) * 100)) : 0;
      tvVotingBar.style.width = `${pct}%`;

      tvVotingPlayers.innerHTML = "";
      players.forEach((p) => {
        const voted = r.voted_player_ids.includes(p.id);
        const chip = document.createElement("span");
        chip.className = `player-chip${voted ? " voted" : ""}`;
        chip.style.fontSize = "1.1rem";
        chip.textContent = voted ? `${p.name} — Voted` : `${p.name} — Waiting...`;
        tvVotingPlayers.appendChild(chip);
      });
      return;
    }

    if (state.phase === "reveal" && state.current_round && state.reveal) {
      tvReveal.classList.remove("hidden");
      const r = state.current_round;
      const rev = state.reveal;
      tvRevealRound.textContent = `Round ${r.round_number} of ${r.total_rounds} Reveal`;
      tvRevealAnswer.textContent = rev.answer;
      tvRevealAuthor.textContent = rev.author_name;

      tvRevealGuesses.innerHTML = "";
      rev.guesses.forEach((g) => {
        const row = document.createElement("div");
        row.className = "guess-row";
        let badge = `<span class="badge">Missed</span>`;
        if (g.is_author) {
          badge = `<span class="badge badge-gold">Author</span>`;
        } else if (g.is_correct) {
          badge = `<span class="badge badge-live">+1 pt</span>`;
        }
        row.innerHTML = `
          <span><strong>${escapeHtml(g.voter_name)}</strong> → ${escapeHtml(g.guessed_name)}</span>
          ${badge}
        `;
        tvRevealGuesses.appendChild(row);
      });

      renderLeaderboard(tvRevealLeaderboard, state.leaderboard || []);
      return;
    }

    if (state.phase === "finished") {
      tvFinished.classList.remove("hidden");
      const board = state.leaderboard || [];
      tvWinnerCallout.textContent = formatWinnerCallout(board);
      renderLeaderboard(tvFinalLeaderboard, board, { showMedals: true });
    }
  }

  async function loadShareInfo() {
    try {
      const res = await fetch("/api/share-info");
      if (!res.ok) return;
      const info = await res.json();
      tvSubmitUrl.textContent = info.submit_url;
      tvPlayUrl.textContent = info.play_url;
    } catch {
      // ignore
    }
  }

  function connectWs() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${window.location.host}/ws`);
    ws.addEventListener("open", () => {
      connDot.className = "status-dot";
      connText.textContent = "Live";
    });
    ws.addEventListener("message", (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "state" && msg.data) {
          render(msg.data);
        }
      } catch {
        // ignore
      }
    });
    ws.addEventListener("close", () => {
      connDot.className = "status-dot offline";
      connText.textContent = "Reconnecting...";
      reconnectTimer = setTimeout(connectWs, 2000);
    });
    ws.addEventListener("error", () => ws.close());
  }

  loadShareInfo();
  connectWs();
})();
