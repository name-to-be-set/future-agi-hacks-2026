// candidate-interview.js
// The candidate's first screen: read the interview link token from the query string, ask the
// server what this interview is, and start the session when the candidate agrees.
// Candidates carry no employer token, so every call here is a plain fetch.

(function () {
  const token = param("token");
  const storeKey = token ? "session:" + token : null;
  const title = document.getElementById("interview-title");
  const intro = document.getElementById("intro-line");
  const noticeList = document.getElementById("notice-list");
  const form = document.getElementById("candidate-start-form");
  const agree = document.getElementById("agree");
  const okLine = document.getElementById("interview-start-feedback");
  const errLine = document.getElementById("interview-error");
  const activeView = document.getElementById("interview-active-view");
  const deletedView = document.getElementById("interview-deleted-view");
  const deleteBtn = document.getElementById("delete-data-btn");
  const restoreBtn = document.getElementById("restore-interview-btn");
  const startBtn = document.getElementById("start-interview-btn");

  let noticeVersion = "";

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

  // Icons for the notice rows, chosen from the wording of each point.
  function iconFor(heading) {
    const text = String(heading || "").toLowerCase();
    if (text.includes("ai") || text.includes("agent")) return "smart_toy";
    if (text.includes("record") || text.includes("collect") || text.includes("stored")) return "visibility_off";
    if (text.includes("keep") || text.includes("long") || text.includes("retention")) return "schedule";
    if (text.includes("review") || text.includes("person") || text.includes("human")) return "person_search";
    if (text.includes("optional") || text.includes("extra")) return "tune";
    if (text.includes("delete") || text.includes("remove")) return "delete_sweep";
    if (text.includes("voice") || text.includes("audio")) return "mic";
    return "info";
  }

  // The server's consent notice, drawn in the four card skins the design uses.
  function renderNotice(points) {
    const skins = [
      "bg-glacier text-on-glacier border-glacier-border",
      "bg-pine text-on-pine border-pine-border",
      "bg-aurora text-on-aurora border-aurora-border",
      "bg-solstice text-on-solstice border-solstice-border",
    ];
    noticeList.replaceChildren();
    points.forEach(function (point, index) {
      const badge = el("span", "w-9 h-9 rounded-full " + skins[index % skins.length] + " inline-flex items-center justify-center shrink-0", {}, [
        el("span", "material-symbols-outlined text-title-md", { "aria-hidden": "true", text: iconFor(point.heading) }),
      ]);
      const line = el("p", "font-body text-body-md text-on-surface", { "data-design-text-token": "body-md" });
      line.appendChild(el("strong", "font-title", { text: point.heading + ": " }));
      line.appendChild(document.createTextNode(point.text));
      noticeList.appendChild(
        el("div", "flex items-start gap-gutter-md rounded bg-surface-container-lowest border border-outline-variant p-gutter-md", {}, [badge, line]),
      );
    });
  }

  async function load() {
    if (!token) {
      form.hidden = true;
      showError("This link is not a complete interview link. Ask the employer to send it again.");
      return;
    }

    // A candidate who already agreed in this browser goes straight to the questions.
    if (localStorage.getItem(storeKey)) {
      location.replace("CandidateInterviewSession.html?token=" + encodeURIComponent(token));
      return;
    }

    try {
      const info = await fetch(`/interview/${encodeURIComponent(token)}/info`).then(function (response) {
        if (!response.ok) {
          const error = new Error(response.status === 404 ? "This interview link is not valid."
            : response.status === 410 ? "This interview link has expired or has been used too many times."
              : response.status === 403 ? "This role is not open for interviews any more."
                : "Something went wrong (" + response.status + ").");
          error.status = response.status;
          throw error;
        }
        return response.json();
      });

      title.textContent = "Interview for: " + info.title;
      intro.replaceChildren();
      intro.appendChild(el("strong", "font-title text-on-hero-surface", { text: "AI-assisted interview" }));
      intro.appendChild(document.createTextNode(
        " of about " + info.minutes + " minutes. You will answer a few questions and a small job-like task, in writing.",
      ));
      noticeVersion = info.notice.version;
      renderNotice(info.notice.points);
    } catch (error) {
      form.hidden = true;
      showError(errorMessage(error));
    }
  }

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    hideLines();
    if (!agree.checked) {
      showError("Please tick the box to agree before starting.");
      return;
    }
    startBtn.disabled = true;
    try {
      const data = await post(`/interview/${encodeURIComponent(token)}/consent`, {
        agree: true,
        display_name: document.getElementById("candidate-name").value.trim(),
        contact: document.getElementById("candidate-contact").value.trim(),
        notice_version: noticeVersion,
      });
      localStorage.setItem(storeKey, data.session_key);
      localStorage.setItem("interview-title:" + token, title.textContent);
      showOk("Interview session ready. Opening the first question…");
      setTimeout(function () {
        location.href = "CandidateInterviewSession.html?token=" + encodeURIComponent(token);
      }, 500);
    } catch (error) {
      startBtn.disabled = false;
      showError(errorMessage(error));
    }
  });

  deleteBtn.addEventListener("click", async function () {
    hideLines();
    const sessionKey = storeKey && localStorage.getItem(storeKey);
    if (!sessionKey) {
      showError("There is nothing to delete yet: no interview session has been started from this browser.");
      return;
    }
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
