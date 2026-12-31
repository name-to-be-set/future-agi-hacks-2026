// candidate-interview-session.js
// The candidate's answering screen. It resumes the session the landing page started, shows the
// question the server is asking, and posts each answer (or skip) back. The server decides when
// the interview is finished; this script only draws what it is told.
// Candidates carry no employer token, so every call here is a plain fetch.

(function () {
  const token = param("token");
  const storeKey = "session:" + token;
  const title = document.getElementById("session-title");
  const questionRow = document.getElementById("question-row");
  const questionText = document.getElementById("question-text");
  const timer = document.getElementById("session-timer");
  const transcript = document.getElementById("transcript");
  const form = document.getElementById("answer-form");
  const textarea = document.getElementById("candidate-answer");
  const charCount = document.getElementById("char-count");
  const sendBtn = document.getElementById("send-answer-btn");
  const skipBtn = document.getElementById("skip-question-btn");
  const retryBtn = document.getElementById("retry-btn");
  const okLine = document.getElementById("session-feedback");
  const errLine = document.getElementById("session-error");
  const doneView = document.getElementById("session-done-view");
  const doneText = document.getElementById("session-done-text");
  const statusLink = document.getElementById("status-link");
  const activeView = document.getElementById("session-active-view");
  const deletedView = document.getElementById("session-deleted-view");
  const deleteBtn = document.getElementById("delete-data-btn");
  const restoreBtn = document.getElementById("restore-session-btn");

  let sessionKey = token ? localStorage.getItem(storeKey) : null;
  let pendingAnswer = "";

  // POST one interview path. The whole path is spelled out at each call site so this file can be
  // checked against the app's real routes. Failed calls throw the server's own readable message.
  async function post(path, body) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try { data = await response.json(); } catch (e) { /* no JSON body */ }
    if (!response.ok) {
      const error = new Error(typeof data.detail === "string" ? data.detail : "Something went wrong (" + response.status + ").");
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  function showError(text) {
    errLine.textContent = text;
    errLine.classList.remove("hidden");
    okLine.classList.add("hidden");
  }

  function showOk(text) {
    okLine.textContent = text;
    okLine.classList.remove("hidden");
    errLine.classList.add("hidden");
  }

  function hideLines() {
    okLine.classList.add("hidden");
    errLine.classList.add("hidden");
  }

  // A link with no session behind it in this browser: start again from the landing page.
  function backToStart() {
    localStorage.removeItem(storeKey);
    localStorage.removeItem("interview-title:" + token);
    location.replace(`CandidateInterview.html?token=${encodeURIComponent(token)}`);
  }

  // Everything the server said, newest last, as plain text bubbles.
  function renderTranscript(entries) {
    transcript.replaceChildren();
    if (!entries || !entries.length) {
      transcript.hidden = true;
      return;
    }
    transcript.hidden = false;
    entries.forEach(function (entry) {
      const fromAgent = entry.speaker === "agent";
      transcript.appendChild(
        el("p", fromAgent
          ? "font-body text-body-sm text-on-surface text-pretty"
          : "font-body text-body-sm text-on-surface-variant text-pretty", {}, [
          el("strong", "font-title", { text: fromAgent ? "Agent: " : "You: " }),
          document.createTextNode(entry.text),
        ]),
      );
    });
  }

  // Draw one server view: transcript, question, timer, and the finished state if it is over.
  function render(view) {
    renderTranscript(view.transcript);
    timer.textContent = (typeof view.minutes_left === "number" ? view.minutes_left : "—") + " min left";

    if (view.done) {
      form.hidden = true;
      questionRow.hidden = true;
      doneView.hidden = false;
      doneText.textContent = view.message || "Your answers have been sent to the employer.";
      if (view.status_token) {
        statusLink.href = "/app/candidate_status.html?token=" + encodeURIComponent(view.status_token);
      } else {
        statusLink.hidden = true;
      }
      return;
    }

    form.hidden = false;
    questionRow.hidden = false;
    doneView.hidden = true;
    questionText.textContent = view.question || "";
    textarea.value = "";
    pendingAnswer = "";
    charCount.textContent = "0 / 4000";
    retryBtn.hidden = true;
    sendBtn.disabled = false;
    skipBtn.disabled = false;
    textarea.focus();

    // A hint from the server (a repeat after an empty answer, or an injection warning).
    if (view.message) showOk(view.message);
    else hideLines();
  }

  // Send one answer. retry/skip travel as flags, exactly as the backend expects them.
  async function send(extra) {
    hideLines();
    sendBtn.disabled = true;
    skipBtn.disabled = true;
    retryBtn.hidden = true;
    try {
      const view = await post(`/interview/${encodeURIComponent(token)}/answer`, Object.assign({ session_key: sessionKey }, extra));
      render(view);
    } catch (error) {
      sendBtn.disabled = false;
      skipBtn.disabled = false;
      if (error.status === 503) {
        // The answer was saved even though the model failed. Offer a retry, keep the text.
        pendingAnswer = extra.answer || pendingAnswer;
        retryBtn.hidden = false;
        showError(error.message + " Your answer is saved; press \"Try sending again\".");
        return;
      }
      if (error.status === 409) {
        // Already finished: fetch the finished view instead of guessing.
        try { render(await post(`/interview/${encodeURIComponent(token)}/resume`, { session_key: sessionKey })); } catch (e) { showError(errorMessage(e)); }
        return;
      }
      if (error.status === 403) {
        backToStart();
        return;
      }
      showError(errorMessage(error));
    }
  }

  async function load() {
    if (!token || !sessionKey) {
      backToStart();
      return;
    }
    title.textContent = localStorage.getItem("interview-title:" + token) || "Interview";
    try {
      render(await post(`/interview/${encodeURIComponent(token)}/resume`, { session_key: sessionKey }));
    } catch (error) {
      if (error.status === 403) backToStart();
      else {
        form.hidden = true;
        showError(errorMessage(error));
      }
    }
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    const text = textarea.value.trim();
    if (!text) {
      showError("Type an answer, or press \"I can't answer this question\" to skip.");
      return;
    }
    send({ answer: text });
  });

  skipBtn.addEventListener("click", function () {
    send({ skip: true });
  });

  retryBtn.addEventListener("click", function () {
    send({ answer: pendingAnswer, retry: true });
  });

  textarea.addEventListener("input", function () {
    charCount.textContent = textarea.value.length + " / 4000";
  });

  deleteBtn.addEventListener("click", async function () {
    hideLines();
    try {
      await post(`/interview/${encodeURIComponent(token)}/delete`, { session_key: sessionKey });
      localStorage.removeItem(storeKey);
      localStorage.removeItem("interview-title:" + token);
      activeView.classList.add("hidden");
      deletedView.classList.remove("hidden");
    } catch (error) {
      showError(errorMessage(error));
    }
  });

  restoreBtn.addEventListener("click", function () {
    deletedView.classList.add("hidden");
    activeView.classList.remove("hidden");
    hideLines();
  });

  load();
})();
