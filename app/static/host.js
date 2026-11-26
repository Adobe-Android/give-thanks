(() => {
  const pinCard = document.getElementById("pin-card");
  const pinForm = document.getElementById("pin-form");
  const pinInput = document.getElementById("host-pin-input");
  const pinAlert = document.getElementById("pin-alert");

  const dashboard = document.getElementById("host-dashboard");
  const hostAlert = document.getElementById("host-alert");
  const phaseBadge = document.getElementById("host-phase-badge");
  const statusLine = document.getElementById("host-status-line");
  const roundPreview = document.getElementById("host-round-preview");
  const roundLabel = document.getElementById("host-round-label");
  const roundAnswer = document.getElementById("host-round-answer");
  const roundAuthor = document.getElementById("host-round-author");

  const btnStart = document.getElementById("btn-start");
  const btnReveal = document.getElementById("btn-reveal");
  const btnNext = document.getElementById("btn-next");
  const btnResetGame = document.getElementById("btn-reset-game");
  const btnClearAll = document.getElementById("btn-clear-all");
  const btnLogout = document.getElementById("btn-logout");
  const btnToggleAnswers = document.getElementById("btn-toggle-answers");

  const shareSubmitUrl = document.getElementById("share-submit-url");
  const sharePlayUrl = document.getElementById("share-play-url");
  const hostSubCount = document.getElementById("host-sub-count");
  const hostSubmissionsList = document.getElementById("host-submissions-list");
  const hostConnectedChips = document.getElementById("host-connected-chips");
  const hostLeaderboard = document.getElementById("host-leaderboard");

  let showAnswers = false;
  let latestState = null;
  let hostSubmissions = [];
  let ws = null;
  let reconnectTimer = null;

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  function showHostAlert(msg, type = "error") {
    hostAlert.textContent = msg;
    hostAlert.className = `alert alert-${type}`;
    hostAlert.classList.remove("hidden");
  }

  function clearHostAlert() {
    hostAlert.classList.add("hidden");
  }

  async function loadShareInfo() {
    try {
      const res = await fetch("/api/share-info");
      if (!res.ok) return;
      const info = await res.json();
      shareSubmitUrl.textContent = info.submit_url;
      sharePlayUrl.textContent = info.play_url;
    } catch {
      // ignore
    }
  }

  async function fetchHostSubmissions() {
    const res = await fetch("/api/host/submissions");
    if (res.status === 401) {
      showPinGate();
      return false;
    }
    if (!res.ok) return false;
    const data = await res.json();
    hostSubmissions = data.submissions || [];
    renderSubmissions();
    return true;
  }

  function showPinGate() {
    dashboard.classList.add("hidden");
    pinCard.classList.remove("hidden");
    if (ws) {
      ws.close();
      ws = null;
    }
  }

  function showDashboard() {
    pinCard.classList.add("hidden");
    dashboard.classList.remove("hidden");
    loadShareInfo();
    connectWs();
  }

  function renderSubmissions() {
    hostSubCount.textContent = String(hostSubmissions.length);
    hostSubmissionsList.innerHTML = "";
    const inLobby = !latestState || latestState.phase === "lobby";

    if (hostSubmissions.length === 0) {
      hostSubmissionsList.innerHTML = `<p class="muted">No submissions yet. Share the QR code or URL!</p>`;
      return;
    }

    hostSubmissions.forEach((sub) => {
      const row = document.createElement("div");
      row.className = "submission-row";
      const answerHtml = showAnswers
        ? `<div class="muted mt-2">${escapeHtml(sub.answer)}</div>`
        : `<div class="muted mt-2" style="font-style: italic;">Answer hidden</div>`;

      row.innerHTML = `
        <div>
          <strong>${escapeHtml(sub.name)}</strong>
          ${answerHtml}
        </div>
      `;

      if (inLobby) {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-secondary btn-sm";
        delBtn.textContent = "Remove";
        delBtn.addEventListener("click", async () => {
          if (!confirm(`Remove ${sub.name}'s submission?`)) return;
          const res = await fetch(`/api/host/submissions/${sub.id}`, { method: "DELETE" });
          if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            showHostAlert(err.detail || "Could not remove submission.");
            return;
          }
          await fetchHostSubmissions();
        });
        row.appendChild(delBtn);
      }

      hostSubmissionsList.appendChild(row);
    });
  }

  function renderState(state) {
    latestState = state;
    phaseBadge.textContent = state.phase.toUpperCase();

    btnStart.classList.add("hidden");
    btnReveal.classList.add("hidden");
    btnNext.classList.add("hidden");
    roundPreview.classList.add("hidden");

    const count = state.submission_count || 0;
    const connectedCount = (state.connected_player_ids || []).length;

    if (state.phase === "lobby") {
      statusLine.textContent = `${count} submission${count === 1 ? "" : "s"} collected, ${connectedCount} player${connectedCount === 1 ? "" : "s"} connected on /play.`;
      btnStart.classList.remove("hidden");
      btnStart.disabled = count < 2;
      btnStart.textContent = count < 2 ? "Need at least 2 submissions" : `Start Game (${count} rounds)`;
    } else if (state.phase === "voting" && state.current_round) {
      const r = state.current_round;
      const isLastVotingRound = r.round_number >= r.total_rounds;
      statusLine.textContent = `Voting on note ${r.round_number} of ${r.total_rounds} — ${r.votes_cast} of ${r.expected_votes} votes in. Reveals happen after all notes are voted on.`;
      roundPreview.classList.remove("hidden");
      roundLabel.textContent = `Note ${r.round_number} of ${r.total_rounds} (Voting Open)`;
      roundAnswer.textContent = r.answer;
      roundAuthor.textContent = "All authors stay hidden until voting finishes";
      btnReveal.classList.remove("hidden");
      btnReveal.textContent = isLastVotingRound ? "End Voting & Start Reveals" : "Skip to Next Note";
    } else if (state.phase === "reveal" && state.current_round && state.reveal) {
      const r = state.current_round;
      statusLine.textContent = `Revealing note ${r.round_number} of ${r.total_rounds}! ${state.reveal.correct_count} correct guess${state.reveal.correct_count === 1 ? "" : "es"}.`;
      roundPreview.classList.remove("hidden");
      roundLabel.textContent = `Reveal ${r.round_number} of ${r.total_rounds}`;
      roundAnswer.textContent = state.reveal.answer;
      roundAuthor.textContent = `Author: ${state.reveal.author_name}`;
      btnNext.classList.remove("hidden");
      btnNext.textContent = r.round_number >= r.total_rounds ? "Finish & Show Final Standings" : "Reveal Next Answer";
    } else if (state.phase === "finished") {
      statusLine.textContent = "All rounds complete! Reset to play again.";
    }

    // Connected players chips
    hostConnectedChips.innerHTML = "";
    const players = state.players || [];
    if (players.length === 0) {
      hostConnectedChips.innerHTML = `<span class="muted">No guests yet</span>`;
    } else {
      const votedIds = state.current_round ? state.current_round.voted_player_ids : [];
      players.forEach((p) => {
        const hasVoted = state.phase === "voting" && votedIds.includes(p.id);
        const chip = document.createElement("span");
        chip.className = `player-chip${hasVoted ? " voted" : ""}`;
        chip.innerHTML = `<span class="status-dot ${p.connected ? "" : "offline"}"></span>${escapeHtml(p.name)}${hasVoted ? " ✓" : ""}`;
        hostConnectedChips.appendChild(chip);
      });
    }

    // Leaderboard
    hostLeaderboard.innerHTML = "";
    (state.leaderboard || []).forEach((entry, idx) => {
      const rank = entry.rank ?? idx + 1;
      const isWinner = rank === 1 && (entry.score > 0 || (entry.fooled ?? 0) > 0);
      const li = document.createElement("li");
      li.className = `leaderboard-item${isWinner ? " top-1" : ""}`;
      const fooled = entry.fooled ?? 0;
      const fooledLabel = fooled > 0 ? `<span class="muted" style="font-size: 0.82rem; margin-right: 10px;">${fooled} fooled</span>` : "";
      li.innerHTML = `
        <span class="leaderboard-rank">#${rank}</span>
        <span class="leaderboard-name">${escapeHtml(entry.name)}</span>
        ${fooledLabel}
        <span class="leaderboard-score">${entry.score} pt${entry.score === 1 ? "" : "s"}</span>
      `;
      hostLeaderboard.appendChild(li);
    });

    fetchHostSubmissions();
  }

  async function hostPost(path, body = null) {
    clearHostAlert();
    const res = await fetch(path, {
      method: "POST",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 401) {
      showPinGate();
      return;
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showHostAlert(data.detail || "Action failed.");
      return;
    }
    if (data.state) {
      renderState(data.state);
    }
  }

  function connectWs() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (ws) ws.close();
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${window.location.host}/ws`);
    ws.addEventListener("message", (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "state" && msg.data) {
          renderState(msg.data);
        }
      } catch {
        // ignore
      }
    });
    ws.addEventListener("close", () => {
      if (!dashboard.classList.contains("hidden")) {
        reconnectTimer = setTimeout(connectWs, 2000);
      }
    });
  }

  pinForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    pinAlert.classList.add("hidden");
    const pin = pinInput.value.trim();
    const res = await fetch("/api/host/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pin }),
    });
    if (!res.ok) {
      pinAlert.textContent = "Incorrect PIN. Try again.";
      pinAlert.classList.remove("hidden");
      pinInput.select();
      return;
    }
    pinInput.value = "";
    showDashboard();
  });

  btnStart.addEventListener("click", () => hostPost("/api/host/start"));
  btnReveal.addEventListener("click", () => hostPost("/api/host/reveal"));
  btnNext.addEventListener("click", () => hostPost("/api/host/next"));
  btnResetGame.addEventListener("click", () => {
    if (!confirm("Reset scores and return to the lobby? All submitted answers will be kept.")) return;
    hostPost("/api/host/reset", { clear_submissions: false });
  });
  btnClearAll.addEventListener("click", () => {
    if (!confirm("Delete ALL submitted answers and votes? This cannot be undone.")) return;
    hostPost("/api/host/reset", { clear_submissions: true });
  });
  btnLogout.addEventListener("click", async () => {
    await fetch("/api/host/logout", { method: "POST" });
    showPinGate();
  });
  btnToggleAnswers.addEventListener("click", () => {
    showAnswers = !showAnswers;
    btnToggleAnswers.textContent = showAnswers ? "Hide Answers" : "Show Answers";
    renderSubmissions();
  });

  // Check if cookie already authenticates this host browser
  (async () => {
    const authed = await fetchHostSubmissions();
    if (authed) {
      showDashboard();
    } else {
      showPinGate();
    }
  })();
})();
