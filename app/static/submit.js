(() => {
  const formCard = document.getElementById("form-card");
  const doneCard = document.getElementById("done-card");
  const form = document.getElementById("thanks-form");
  const nameInput = document.getElementById("guest-name");
  const answerInput = document.getElementById("guest-answer");
  const charCount = document.getElementById("char-count");
  const submitBtn = document.getElementById("submit-btn");
  const alertBox = document.getElementById("submit-alert");
  const submittedNameEl = document.getElementById("submitted-name");
  const submitAnotherBtn = document.getElementById("submit-another-btn");

  const STORAGE_KEY = "give_thanks_player";

  function showAlert(message, type = "error") {
    alertBox.textContent = message;
    alertBox.className = `alert alert-${type}`;
    alertBox.classList.remove("hidden");
  }

  function clearAlert() {
    alertBox.classList.add("hidden");
  }

  function showDone(name) {
    submittedNameEl.textContent = name;
    formCard.classList.add("hidden");
    doneCard.classList.remove("hidden");
  }

  function showForm() {
    doneCard.classList.add("hidden");
    formCard.classList.remove("hidden");
    nameInput.value = "";
    answerInput.value = "";
    charCount.textContent = "0 / 400";
    clearAlert();
    nameInput.focus();
  }

  answerInput.addEventListener("input", () => {
    charCount.textContent = `${answerInput.value.length} / 400`;
  });

  submitAnotherBtn.addEventListener("click", () => {
    showForm();
  });

  // If this device already submitted and that player still exists on the server, show confirmation
  async function checkExistingSubmission() {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    try {
      const saved = JSON.parse(raw);
      const res = await fetch("/api/state");
      if (!res.ok) return;
      const state = await res.json();
      const exists = (state.players || []).some((p) => p.id === saved.id);
      if (exists) {
        showDone(saved.name);
      } else {
        localStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      // Ignore network/storage errors
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearAlert();

    const name = nameInput.value.trim();
    const answer = answerInput.value.trim();

    if (!name) {
      showAlert("Please enter your name.");
      nameInput.focus();
      return;
    }
    if (!answer) {
      showAlert("Please share what you are most thankful for.");
      answerInput.focus();
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Submitting...";

    try {
      const res = await fetch("/api/submissions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, answer }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showAlert(data.detail || "Could not submit your answer. Please try again.");
        return;
      }

      localStorage.setItem(STORAGE_KEY, JSON.stringify({ id: data.id, name: data.name }));
      showDone(data.name);
    } catch {
      showAlert("Network error — check your Wi-Fi connection and try again.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Submit My Answer";
    }
  });

  checkExistingSubmission();
})();
