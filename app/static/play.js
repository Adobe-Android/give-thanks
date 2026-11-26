(() => {
  const STORAGE_KEY = "give_thanks_player";
  const VOTE_STORAGE_PREFIX = "give_thanks_vote_round_";

  const playerBar = document.getElementById("player-bar");
  const playerPill = document.getElementById("player-pill");
  const topSwitchPlayerBtn = document.getElementById("top-switch-player-btn");
  const connDot = document.getElementById("conn-dot");
  const connText = document.getElementById("conn-text");
  const playAlert = document.getElementById("play-alert");

  const pickSection = document.getElementById("pick-player-section");
  const pickGrid = document.getElementById("pick-player-grid");
  const noPlayersMsg = document.getElementById("no-players-msg");

  const lobbySection = document.getElementById("lobby-section");
  const lobbyCount = document.getElementById("lobby-count");
  const lobbyPlayers = document.getElementById("lobby-players");
  const switchPlayerBtn = document.getElementById("switch-player-btn");

  const votingSection = document.getElementById("voting-section");
  const votingRoundBadge = document.getElementById("voting-round-badge");
  const votingStatusBadge = document.getElementById("voting-status-badge");
  const votingAnswer = document.getElementById("voting-answer");
  const votingProgressBar = document.getElementById("voting-progress-bar");
  const votingProgressText = document.getElementById("voting-progress-text");
  const votingLockHint = document.getElementById("voting-lock-hint");
  const voteChoices = document.getElementById("vote-choices");

  const revealSection = document.getElementById("reveal-section");
  const revealRoundBadge = document.getElementById("reveal-round-badge");
  const revealAnswer = document.getElementById("reveal-answer");
  const revealAuthor = document.getElementById("reveal-author");
  const personalResult = document.getElementById("personal-result");
  const revealGuesses = document.getElementById("reveal-guesses");
  const revealLeaderboard = document.getElementById("reveal-leaderboard");

  const finishedSection = document.getElementById("finished-section");
  const finalWinnerCallout = document.getElementById("final-winner-callout");
  const finalLeaderboard = document.getElementById("final-leaderboard");
  const finalSummary = document.getElementById("final-summary");

  let currentPlayer = loadSavedPlayer();
  let latestState = null;
  let ws = null;
  let reconnectTimer = null;
  let submittingVote = false;

  function loadSavedPlayer() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed.id === "number" && typeof parsed.name === "string") {
        return parsed;
      }
    } catch {
      // ignore
    }
    return null;
  }

  function savePlayer(player) {
    currentPlayer = player;
    if (player) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(player));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
    sendIdentify();
  }

  function showAlert(msg, type = "error") {
    playAlert.textContent = msg;
    playAlert.className = `alert alert-${type}`;
    playAlert.classList.remove("hidden");
  }

  function clearAlert() {
    playAlert.classList.add("hidden");
  }

  function setConnStatus(online) {
    connDot.className = online ? "status-dot" : "status-dot offline";
    connText.textContent = online ? "Live" : "Reconnecting...";
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  function formatWinnerCallout(board) {
    if (!board || board.length === 0) return "Final standings from tonight's Give Thanks game.";
    const winners = board.filter((e, idx) => (e.rank ?? idx + 1) === 1 && (e.score > 0 || (e.fooled ?? 0) > 0));
    if (winners.length === 0) return "Everyone is tied!";
    if (winners.length === 1) {
      const sameScore = board.filter((e) => e.score === winners[0].score).length > 1;
      return sameScore
        ? `Winner (Best Disguise tie-breaker): ${winners[0].name}!`
        : `Winner: ${winners[0].name}!`;
    }
    return `It's a tie! Co-winners: ${winners.map((w) => w.name).join(" & ")}!`;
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
      const isMe = currentPlayer && entry.id === currentPlayer.id;
      const medalHtml =
        showMedals && MEDALS[rank]
          ? `<span class="leaderboard-medal" aria-label="${rank === 1 ? "Gold" : rank === 2 ? "Silver" : "Bronze"} medal">${MEDALS[rank]}</span>`
          : "";
      const fooled = entry.fooled ?? 0;
      const fooledLabel = fooled > 0 ? `<span class="muted" style="font-size: 0.82rem; margin-right: 10px;">${fooled} fooled</span>` : "";
      li.innerHTML = `
        <span class="leaderboard-rank">${medalHtml}#${rank}</span>
        <span class="leaderboard-name">${escapeHtml(entry.name)}${isMe ? " (You)" : ""}</span>
        ${fooledLabel}
        <span class="leaderboard-score">${entry.score} pt${entry.score === 1 ? "" : "s"}</span>
      `;
      el.appendChild(li);
    });
  }

  function getSavedVoteForRound(roundIdx) {
    if (!currentPlayer) return null;
    const raw = sessionStorage.getItem(`${VOTE_STORAGE_PREFIX}${currentPlayer.id}_${roundIdx}`);
    return raw ? Number(raw) : null;
  }

  function setSavedVoteForRound(roundIdx, guessedId) {
    if (!currentPlayer) return;
    sessionStorage.setItem(`${VOTE_STORAGE_PREFIX}${currentPlayer.id}_${roundIdx}`, String(guessedId));
  }

  async function castVote(guessedId) {
    if (!currentPlayer || !latestState || latestState.phase !== "voting" || submittingVote) return;
    submittingVote = true;
    clearAlert();
    try {
      const res = await fetch("/api/votes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voter_id: currentPlayer.id,
          guessed_id: guessedId,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showAlert(data.detail || "Could not record your vote.");
        return;
      }
      setSavedVoteForRound(latestState.current_round_index, guessedId);
      if (data.state) {
        render(data.state);
      }
    } catch {
      showAlert("Network error while voting. Tap again to retry.");
    } finally {
      submittingVote = false;
    }
  }

  function render(state) {
    latestState = state;
    const players = state.players || [];

    // Validate that saved player still exists
    if (currentPlayer) {
      const match = players.find((p) => p.id === currentPlayer.id);
      if (!match) {
        currentPlayer = null;
        localStorage.removeItem(STORAGE_KEY);
      } else {
        currentPlayer = { id: match.id, name: match.name };
      }
    }

    if (currentPlayer) {
      playerPill.textContent = `Playing as ${currentPlayer.name}`;
      playerBar.classList.remove("hidden");
    } else {
      playerBar.classList.add("hidden");
    }

    pickSection.classList.add("hidden");
    lobbySection.classList.add("hidden");
    votingSection.classList.add("hidden");
    revealSection.classList.add("hidden");
    finishedSection.classList.add("hidden");

    if (!currentPlayer) {
      pickSection.classList.remove("hidden");
      pickGrid.innerHTML = "";
      if (players.length === 0) {
        noPlayersMsg.classList.remove("hidden");
      } else {
        noPlayersMsg.classList.add("hidden");
        players.forEach((p) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "choice-btn";
          btn.textContent = p.name;
          btn.addEventListener("click", () => {
            savePlayer({ id: p.id, name: p.name });
            render(latestState);
          });
          pickGrid.appendChild(btn);
        });
      }
      return;
    }

    if (state.phase === "lobby") {
      lobbySection.classList.remove("hidden");
      lobbyCount.textContent = String(players.length);
      lobbyPlayers.innerHTML = "";
      players.forEach((p) => {
        const chip = document.createElement("span");
        chip.className = "player-chip";
        chip.innerHTML = `<span class="status-dot ${p.connected ? "" : "offline"}"></span>${escapeHtml(p.name)}`;
        lobbyPlayers.appendChild(chip);
      });
      return;
    }

    if (state.phase === "voting" && state.current_round) {
      votingSection.classList.remove("hidden");
      const r = state.current_round;
      votingRoundBadge.textContent = `Round ${r.round_number} of ${r.total_rounds}`;
      votingAnswer.textContent = r.answer;

      const voted = r.voted_player_ids.includes(currentPlayer.id);
      const savedChoice = voted ? getSavedVoteForRound(state.current_round_index) : null;
      const pct = r.expected_votes > 0 ? Math.min(100, Math.round((r.votes_cast / r.expected_votes) * 100)) : 0;

      votingProgressBar.style.width = `${pct}%`;
      votingProgressText.textContent = `${r.votes_cast} of ${r.expected_votes} voted`;
      votingStatusBadge.textContent = voted ? "Vote locked in!" : "Pick who wrote this";
      votingStatusBadge.className = voted ? "badge badge-live" : "badge";
      votingLockHint.textContent = voted ? "You can still tap to change until everyone votes" : "";

      voteChoices.innerHTML = "";
      players.forEach((p) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `choice-btn${savedChoice === p.id ? " selected" : ""}`;
        btn.textContent = p.name;
        btn.addEventListener("click", () => castVote(p.id));
        voteChoices.appendChild(btn);
      });
      return;
    }

    if (state.phase === "reveal" && state.reveal && state.current_round) {
      revealSection.classList.remove("hidden");
      const r = state.current_round;
      const rev = state.reveal;
      revealRoundBadge.textContent = `Round ${r.round_number} of ${r.total_rounds} Reveal`;
      revealAnswer.textContent = rev.answer;
      revealAuthor.textContent = rev.author_name;

      const myGuess = rev.guesses.find((g) => g.voter_id === currentPlayer.id);
      personalResult.classList.remove("hidden");
      if (rev.author_id === currentPlayer.id) {
        personalResult.className = "alert alert-info";
        personalResult.textContent = `That was your note! ${rev.correct_count} guest${rev.correct_count === 1 ? "" : "s"} guessed it was you.`;
      } else if (myGuess && myGuess.is_correct) {
        personalResult.className = "alert alert-success";
        personalResult.textContent = "Nice! You guessed right (+1 point).";
      } else if (myGuess) {
        personalResult.className = "alert alert-error";
        personalResult.textContent = `You guessed ${myGuess.guessed_name}. Better luck next round!`;
      } else {
        personalResult.className = "alert alert-info";
        personalResult.textContent = "You didn't get a vote in this round.";
      }

      revealGuesses.innerHTML = "";
      if (rev.guesses.length === 0) {
        revealGuesses.innerHTML = `<p class="muted">No votes were cast this round.</p>`;
      } else {
        rev.guesses.forEach((g) => {
          const row = document.createElement("div");
          row.className = "guess-row";
          let badge = `<span class="badge">Missed</span>`;
          if (g.is_author) {
            badge = `<span class="badge badge-gold">Author (0 pts)</span>`;
          } else if (g.is_correct) {
            badge = `<span class="badge badge-live">+1 pt</span>`;
          }
          row.innerHTML = `
            <span><strong>${escapeHtml(g.voter_name)}</strong> guessed <strong>${escapeHtml(g.guessed_name)}</strong></span>
            ${badge}
          `;
          revealGuesses.appendChild(row);
        });
      }

      renderLeaderboard(revealLeaderboard, state.leaderboard || []);
      return;
    }

    if (state.phase === "finished") {
      finishedSection.classList.remove("hidden");
      const board = state.leaderboard || [];
      finalWinnerCallout.textContent = formatWinnerCallout(board);
      renderLeaderboard(finalLeaderboard, board, { showMedals: true });
      finalSummary.innerHTML = "";
      (state.summary || []).forEach((item) => {
        const div = document.createElement("div");
        div.className = "submission-row";
        div.innerHTML = `
          <div>
            <strong>${escapeHtml(item.author_name)}</strong>
            <div class="muted mt-2">${escapeHtml(item.answer)}</div>
          </div>
          <span class="badge">#${item.round_number}</span>
        `;
        finalSummary.appendChild(div);
      });
    }
  }

  function sendIdentify() {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "identify", player_id: currentPlayer ? currentPlayer.id : null }));
    }
  }

  function connectWs() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const query = currentPlayer ? `?player_id=${encodeURIComponent(currentPlayer.id)}` : "";
    ws = new WebSocket(`${proto}://${window.location.host}/ws${query}`);

    ws.addEventListener("open", () => {
      setConnStatus(true);
      sendIdentify();
    });

    ws.addEventListener("message", (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "state" && msg.data) {
          render(msg.data);
        }
      } catch {
        // ignore malformed messages
      }
    });

    ws.addEventListener("close", () => {
      setConnStatus(false);
      reconnectTimer = setTimeout(connectWs, 2000);
    });

    ws.addEventListener("error", () => {
      ws.close();
    });
  }

  function handleSwitchPlayer() {
    clearAlert();
    savePlayer(null);
    if (latestState) render(latestState);
  }

  switchPlayerBtn.addEventListener("click", handleSwitchPlayer);
  topSwitchPlayerBtn.addEventListener("click", handleSwitchPlayer);

  connectWs();
})();
