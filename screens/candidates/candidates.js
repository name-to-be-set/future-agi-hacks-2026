// candidates.js
// The candidates page: title, stage filter, ranked list, decisions, bulk messages and the assistant.
// It exists because the design only showed the empty state and filter pills; the list itself is real data
// from GET /report/{role}. Names never appear here: the server calls everyone "Candidate #id".

(function () {
  const roleId = requireRole();
  if (!roleId) return;

  const status = makeStatus();
  const panel = {
    title: document.getElementById("page-title"),
    empty: document.getElementById("empty-state"),
    pills: document.getElementById("stage-pills"),
    table: document.getElementById("candidates-panel"),
    rows: document.getElementById("candidate-rows"),
    count: document.getElementById("list-count"),
    filterEmpty: document.getElementById("filter-empty"),
    bulkResult: document.getElementById("bulk-result"),
    bulkKind: document.getElementById("bulk-kind"),
    bulkInclude: document.getElementById("bulk-include-rejected"),
    bulkPreview: document.getElementById("bulk-preview-btn"),
    assistantResult: document.getElementById("assistant-result"),
    assistantPrompt: document.getElementById("assistant-prompt"),
    assistantAsk: document.getElementById("assistant-ask-btn"),
  };

  let data = null;          // the whole reply from GET /report/{role}
  let activeStage = "all";  // which stage pill is showing
  const selected = new Set();  // candidate ids ticked for a bulk message
  let lastPreview = null;      // the preview we last showed, needed to confirm the send
  const assistantHistory = []; // earlier employer messages, sent back with each question

  // ---- who is deciding ----
  // A decision is the human gate, so the name is recorded once and remembered in this browser.
  function humanName() {
    let name = localStorage.getItem("employer_name");
    if (!name) {
      name = (prompt("Your name (it is recorded as who made the decision):") || "").trim() || "employer";
      localStorage.setItem("employer_name", name);
    }
    return name;
  }

  // ---- pills ----

  function pillCount(stage) {
    if (stage === "all") return data.candidates.length;
    return data.counts[stage] || 0;
  }

  function renderPills() {
    panel.pills.replaceChildren();
    const stages = [["all", "All"], ...STAGE_ORDER.map((stage) => [stage, data.stage_labels[stage] || stage])];
    for (const [stage, label] of stages) {
      const on = stage === activeStage;
      const button = el("button", on
        ? "stage-pill rounded-full bg-accent text-on-accent px-gutter-md py-gutter-xs font-label text-label-md tabular-nums"
        : "stage-pill rounded-full bg-surface-container-lowest border border-outline-variant text-on-surface hover:bg-surface-container px-gutter-md py-gutter-xs font-label text-label-md tabular-nums", {
        type: "button",
        role: "tab",
        "aria-selected": String(on),
        text: `${label} (${pillCount(stage)})`,
        onclick: () => {
          activeStage = stage;
          renderPills();
          renderRows();
        },
      });
      panel.pills.appendChild(button);
    }
  }

  // ---- the list ----

  function visibleRows() {
    if (activeStage === "all") return data.candidates;
    return data.candidates.filter((row) => row.stage === activeStage);
  }

  // A flag's readable text, when the server gave one. Never parsed as HTML.
  function flagText(flag) {
    for (const key of ["note", "reason", "detail", "message"]) {
      if (typeof flag[key] === "string" && flag[key].trim()) return flag[key];
    }
    return "";
  }

  function flagChip(flag) {
    const label = String(flag.type || "flag").replace(/_/g, " ");
    const text = flagText(flag);
    return el("span", "inline-flex items-center rounded-full bg-solstice text-on-solstice border border-solstice-border px-gutter-sm py-0.5 font-label text-label-sm", {
      title: text || label,
      text: label,
    });
  }

  function scoreCell(row) {
    if (row.final_percent === null || row.final_percent === undefined) {
      return el("span", "font-body text-body-sm text-on-surface-variant", { text: "Not scored" });
    }
    return el("span", "font-label text-label-md text-on-surface tabular-nums", { text: `${row.final_percent}%` });
  }

  function confidenceCell(row) {
    if (!row.confidence) return el("span", "font-body text-body-sm text-on-surface-variant", { text: "—" });
    return el("span", "font-body text-body-sm text-on-surface", { text: row.confidence });
  }

  // The three human decisions. Nothing else in the system can decide for anyone.
  function decisionCell(row) {
    const cell = el("td", "px-gutter-md py-gutter-sm align-top");
    const box = el("div", "flex flex-col gap-gutter-xs");

    if (row.decision) {
      box.appendChild(el("span", "inline-flex w-fit items-center rounded-full bg-glacier text-on-glacier border border-glacier-border px-gutter-sm py-0.5 font-label text-label-sm", {
        text: `Decided: ${row.decision.replace(/_/g, " ")}`,
      }));
    }
    if (row.review_open) {
      box.appendChild(el("span", "inline-flex w-fit items-center rounded-full bg-frost text-on-frost border border-frost-border px-gutter-sm py-0.5 font-label text-label-sm", {
        text: "In the review queue",
      }));
    }

    const buttons = el("div", "flex flex-wrap gap-gutter-xs");
    for (const [decision, label, tone] of [
      ["shortlist", "Shortlist", "bg-success text-on-success border-success"],
      ["ask_more", "Ask more", "bg-glacier text-on-glacier border-glacier-border"],
      ["reject", "Not selected", "bg-surface-container-lowest text-on-surface border-outline-variant"],
    ]) {
      buttons.appendChild(el("button", `rounded-full border px-gutter-sm py-0.5 font-label text-label-sm ${tone} hover:opacity-90`, {
        type: "button",
        text: label,
        onclick: () => decide(row, decision),
      }));
    }
    box.appendChild(buttons);
    cell.appendChild(box);
    return cell;
  }

  async function decide(row, decision) {
    const body = { decision, by_human: humanName() };
    // An open review item can only be closed by a decision that carries a reason.
    if (row.review_open) {
      const reason = (prompt("This candidate is in the review queue. A reason is required to close the item:") || "").trim();
      if (!reason) {
        status.show("Not decided: the review queue item needs a reason.", "error");
        return;
      }
      body.reason = reason;
    }
    try {
      await employerPost(`/decision/${row.candidate_id}`, "POST", body);
      status.show(`${row.label} marked "${decision.replace(/_/g, " ")}" by ${body.by_human}.`, "ok");
      await load();
    } catch (error) {
      status.show(errorMessage(error), "error");
    }
  }

  function rowElement(row) {
    const tr = el("tr", "border-t border-outline-variant hover:bg-surface-container-low");

    // Tick box for bulk messaging.
    const tick = el("input", "rounded-sm border-outline text-primary focus:ring-accent", {
      type: "checkbox",
      "aria-label": `Select ${row.label}`,
      onchange: (event) => {
        if (event.target.checked) selected.add(row.candidate_id);
        else selected.delete(row.candidate_id);
        lastPreview = null;   // the selection changed, so any earlier preview is stale
        panel.bulkResult.hidden = true;
      },
    });
    tick.checked = selected.has(row.candidate_id);
    tr.appendChild(el("td", "px-gutter-md py-gutter-sm align-top", {}, [tick]));

    const labelBox = el("div", "flex flex-col gap-0.5", {}, [
      el("span", "font-label text-label-md text-on-surface", { text: row.label }),
    ]);
    if (row.message_pending) {
      labelBox.appendChild(el("span", "font-body text-body-sm text-on-surface-variant", { text: "Reply still owed" }));
    }
    tr.appendChild(el("td", "px-gutter-md py-gutter-sm align-top", {}, [labelBox]));
    tr.appendChild(el("td", "px-gutter-md py-gutter-sm align-top", {}, [scoreCell(row)]));
    tr.appendChild(el("td", "px-gutter-md py-gutter-sm align-top font-body text-body-sm text-on-surface tabular-nums", {
      text: `${Math.round((row.coverage || 0) * 100)}%`,
    }));
    tr.appendChild(el("td", "px-gutter-md py-gutter-sm align-top", {}, [confidenceCell(row)]));
    tr.appendChild(el("td", "px-gutter-md py-gutter-sm align-top", {}, [
      el("span", "inline-flex items-center rounded-full bg-surface-container border border-outline-variant px-gutter-sm py-0.5 font-label text-label-sm", {
        text: row.stage_label,
      }),
    ]));

    const flags = el("td", "px-gutter-md py-gutter-sm align-top");
    if (row.flags && row.flags.length) {
      const wrap = el("div", "flex flex-wrap gap-gutter-xs");
      for (const flag of row.flags) wrap.appendChild(flagChip(flag));
      flags.appendChild(wrap);
    } else {
      flags.appendChild(el("span", "font-body text-body-sm text-on-surface-variant", { text: "—" }));
    }
    tr.appendChild(flags);

    tr.appendChild(decisionCell(row));
    return tr;
  }

  function renderRows() {
    const rows = visibleRows();
    panel.rows.replaceChildren();
    panel.table.hidden = rows.length === 0;
    panel.filterEmpty.hidden = rows.length !== 0 || data.candidates.length === 0;
    panel.empty.hidden = data.candidates.length !== 0;
    panel.count.textContent = `${rows.length} of ${data.candidates.length} shown`;
    for (const row of rows) panel.rows.appendChild(rowElement(row));
  }

  // ---- bulk messages ----

  async function previewBulk() {
    if (!selected.size) {
      status.show("Tick at least one candidate in the list first.", "error");
      return;
    }
    const request = {
      role_id: Number(roleId),
      candidate_ids: [...selected],
      kind: panel.bulkKind.value,
      include_rejected: panel.bulkInclude.checked,
    };
    panel.bulkPreview.disabled = true;
    try {
      const result = await employerPost("/message/bulk/preview", "POST", request);
      lastPreview = { request, result };
      showPreview(result);
    } catch (error) {
      status.show(errorMessage(error), "error");
    } finally {
      panel.bulkPreview.disabled = false;
    }
  }

  // Show every message with the merge fields filled in, then ask for the exact count.
  function showPreview(result) {
    panel.bulkResult.replaceChildren();
    panel.bulkResult.hidden = false;

    panel.bulkResult.appendChild(el("p", "font-label text-label-md text-on-surface", {
      text: `${result.recipient_count} message(s) will be prepared. Nothing is sent until you confirm the count.`,
    }));

    for (const recipient of result.recipients) {
      panel.bulkResult.appendChild(el("div", "rounded border border-outline-variant bg-surface-container-low p-gutter-md flex flex-col gap-gutter-xs", {}, [
        el("span", "font-label text-label-sm text-on-surface-variant", { text: recipient.label }),
        el("span", "font-title text-title-md text-on-surface", { text: recipient.subject }),
        el("span", "font-body text-body-sm text-on-surface whitespace-pre-wrap", { text: recipient.body }),
      ]));
    }

    if (result.excluded && result.excluded.length) {
      panel.bulkResult.appendChild(el("p", "font-body text-body-sm text-on-surface-variant", {
        text: `Left out: ${result.excluded.map((x) => `${x.label} (${x.reason})`).join(", ")}`,
      }));
    }

    if (!result.recipient_count) return;

    const confirmInput = el("input", "w-32 rounded bg-surface-container-lowest border border-outline-variant px-gutter-md py-gutter-sm font-body text-body-md text-on-surface tabular-nums", {
      type: "number",
      min: "0",
      placeholder: String(result.recipient_count),
      "aria-label": "Type the recipient count to confirm",
    });
    const sendButton = el("button", "inline-flex items-center justify-center rounded-full bg-success text-on-success px-gutter-lg py-gutter-sm font-label text-label-md shadow-sm hover:-translate-y-0.5 transition-transform", {
      type: "button",
      text: "Confirm and send",
      onclick: () => sendBulk(result, confirmInput),
    });
    panel.bulkResult.appendChild(el("div", "flex flex-wrap items-center gap-gutter-sm pt-gutter-xs", {}, [
      el("label", "flex items-center gap-gutter-xs font-body text-body-sm text-on-surface", {}, [
        document.createTextNode("Type the number of recipients to confirm:"),
        confirmInput,
      ]),
      sendButton,
    ]));
  }

  async function sendBulk(result, confirmInput) {
    if (!lastPreview) return;
    try {
      const sent = await employerPost("/message/bulk/send", "POST", {
        ...lastPreview.request,
        confirm_count: Number(confirmInput.value),
        preview_hash: result.preview_hash,
        by_human: humanName(),
      });
      status.show(`${sent.count} message(s) approved and sent to the candidate inbox.`, "ok");
      panel.bulkResult.hidden = true;
      lastPreview = null;
      selected.clear();
      await load();
    } catch (error) {
      status.show(errorMessage(error), "error");
    }
  }

  // ---- assistant ----

  async function askAssistant() {
    const message = panel.assistantPrompt.value.trim();
    if (!message) return;
    panel.assistantAsk.disabled = true;
    panel.assistantResult.hidden = false;
    panel.assistantResult.replaceChildren(
      el("p", "font-body text-body-sm text-on-surface-variant", { text: "Thinking..." }),
    );
    try {
      const reply = await employerPost(`/employer/assistant/${roleId}/chat`, "POST", {
        message,
        history: assistantHistory,
      });
      assistantHistory.push(message);
      panel.assistantResult.replaceChildren(
        el("p", "font-body text-body-md text-on-surface whitespace-pre-wrap", { text: reply.reply }),
      );
      // A write tool only ever returns a proposal; it runs after the employer confirms it.
      if (reply.pending_action) {
        const confirm = el("button", "rounded-full bg-success text-on-success px-gutter-md py-gutter-xs font-label text-label-sm", {
          type: "button",
          text: "Confirm",
          onclick: () => resolveAction(reply.pending_action, true),
        });
        const cancel = el("button", "rounded-full bg-surface-container-lowest border border-outline-variant px-gutter-md py-gutter-xs font-label text-label-sm", {
          type: "button",
          text: "Cancel",
          onclick: () => resolveAction(reply.pending_action, false),
        });
        panel.assistantResult.appendChild(el("div", "flex flex-wrap items-center gap-gutter-sm pt-gutter-xs", {}, [
          el("span", "font-body text-body-sm text-on-surface-variant", { text: "It prepared something. It waits until you confirm:" }),
          confirm,
          cancel,
        ]));
      }
      panel.assistantPrompt.value = "";
    } catch (error) {
      panel.assistantResult.replaceChildren(
        el("p", "font-body text-body-md text-error", { text: errorMessage(error) }),
      );
    } finally {
      panel.assistantAsk.disabled = false;
    }
  }

  async function resolveAction(actionId, confirm) {
    // The action name is a fixed word, not an id, so it is written out in full on both branches.
    const path = confirm
      ? `/employer/assistant/actions/${actionId}/confirm`
      : `/employer/assistant/actions/${actionId}/cancel`;
    try {
      await employerPost(path, "POST", {
        confirm,
        by_human: humanName(),
      });
      status.show(confirm ? "Confirmed. It has been carried out." : "Cancelled. Nothing was changed.", "ok");
      panel.assistantResult.hidden = true;
      await load();
    } catch (error) {
      status.show(errorMessage(error), "error");
    }
  }

  // ---- loading ----

  async function load() {
    try {
      data = await employerJson(`/report/${roleId}`);
      panel.title.textContent = `Candidates for: ${data.title}`;
      renderPills();
      renderRows();
    } catch (error) {
      panel.title.textContent = "Candidates";
      panel.pills.replaceChildren();
      panel.rows.replaceChildren();
      panel.table.hidden = true;
      panel.empty.hidden = false;
      status.show(errorMessage(error), "error");
    }
  }

  panel.bulkPreview.addEventListener("click", previewBulk);
  panel.assistantAsk.addEventListener("click", askAssistant);
  panel.assistantPrompt.addEventListener("keydown", (event) => {
    if (event.key === "Enter") askAssistant();
  });

  load();
})();
