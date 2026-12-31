// brief.js
// The "Role brief and scorecard" page: generate, read, edit, approve, and make an interview link.
// It exists because the design only showed the empty state; the brief and scorecard come from the server.
// Nothing here invents content: every line shown is what GET /employer/brief/{role} returned.

(function () {
  const roleId = requireRole();
  if (!roleId) return;

  const status = makeStatus();
  const Q = `?role=${encodeURIComponent(roleId)}`;

  const panel = {
    empty: document.getElementById("empty-state"),
    approval: document.getElementById("approval-state"),
    approvalText: document.getElementById("approval-text"),
    title: document.getElementById("role-title"),
    brief: document.getElementById("brief-panel"),
    briefSummary: document.getElementById("brief-summary"),
    briefSections: document.getElementById("brief-sections"),
    scorecard: document.getElementById("scorecard-panel"),
    scorecardRows: document.getElementById("scorecard-rows"),
    plan: document.getElementById("plan-panel"),
    planSections: document.getElementById("plan-sections"),
    edit: document.getElementById("edit-panel"),
    editFields: document.getElementById("edit-fields"),
    linkSlot: document.getElementById("link-slot"),
    generate: document.getElementById("generate-btn"),
    editBtn: document.getElementById("edit-btn"),
    approve: document.getElementById("approve-btn"),
    link: document.getElementById("link-btn"),
    save: document.getElementById("save-btn"),
    cancel: document.getElementById("cancel-btn"),
  };

  // Which brief list is which, in the order they are shown.
  const LISTS = [
    ["responsibilities", "Responsibilities"],
    ["must_haves", "Must-haves"],
    ["nice_to_haves", "Nice to haves"],
    ["deal_breakers", "Deal-breakers"],
    ["unknowns", "Unknowns (the agent could not find these in your intake)"],
  ];

  // Interview stages, in the order they happen, with plain-English headings.
  const STATES = [
    ["BACKGROUND", "Background"],
    ["SKILL_TASK", "Skill task"],
    ["CONSISTENCY", "Consistency"],
    ["SITUATIONS", "Situations"],
    ["MULTITASK", "Multitasking"],
  ];

  // The quality keys in their fixed order (backend/qualities.py).
  const QUALITY_ORDER = ["clear_need", "skill", "experience", "honesty", "mindset", "multitasking", "calm", "communication", "collaboration"];

  let plan = null;

  // ---- rendering ----

  function listBlock(heading, items) {
    if (!items || !items.length) return null;
    const bullets = el("ul", "flex flex-col gap-gutter-xs", {});
    for (const item of items) {
      bullets.appendChild(el("li", "flex items-start gap-gutter-xs font-body text-body-md text-on-surface", {}, [
        el("span", "material-symbols-outlined text-label-lg text-on-surface-variant mt-0.5", { "aria-hidden": "true", text: "check" }),
        el("span", null, { text: item }),
      ]));
    }
    return el("div", "glass-card rounded-lg border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm", {}, [
      el("h3", "font-title text-title-md text-on-surface", { text: heading }),
      bullets,
    ]);
  }

  function renderBrief() {
    const brief = plan.brief;
    panel.briefSummary.textContent = brief.summary;
    panel.briefSections.replaceChildren();
    for (const [key, heading] of LISTS) {
      const block = listBlock(heading, brief[key]);
      if (block) panel.briefSections.appendChild(block);
    }
    panel.brief.hidden = false;
  }

  function renderScorecard() {
    const card = plan.scorecard;
    panel.scorecardRows.replaceChildren();
    for (const key of QUALITY_ORDER) {
      const quality = card.qualities[key];
      if (!quality) continue;
      const weight = Number(card.weights[key] || 0);
      const row = el("div", "glass-card rounded-lg border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm", {}, [
        el("div", "flex flex-wrap items-center justify-between gap-gutter-sm", {}, [
          el("h3", "font-title text-title-md text-on-surface", { text: quality.name }),
          el("span", "inline-flex items-center rounded-full bg-glacier text-on-glacier border border-glacier-border px-gutter-md py-gutter-xs font-label text-label-sm tabular-nums", {
            text: `${weight}%`,
          }),
        ]),
      ]);
      if (quality.good_evidence.length) {
        const items = el("ul", "flex flex-col gap-gutter-xs", {});
        for (const item of quality.good_evidence) {
          items.appendChild(el("li", "flex items-start gap-gutter-xs font-body text-body-sm text-on-surface-variant", {}, [
            el("span", "material-symbols-outlined text-label-sm mt-0.5", { "aria-hidden": "true", text: "format_quote" }),
            el("span", null, { text: item }),
          ]));
        }
        row.appendChild(el("div", "flex flex-col gap-gutter-xs", {}, [
          el("span", "font-label text-label-sm text-on-surface-variant", { text: "What good evidence looks like" }),
          items,
        ]));
      }
      panel.scorecardRows.appendChild(row);
    }
    panel.scorecard.hidden = false;
  }

  function renderPlan() {
    panel.planSections.replaceChildren();
    for (const [state, heading] of STATES) {
      const questions = plan.scorecard.question_plan[state] || [];
      if (!questions.length) continue;
      const items = el("ol", "flex flex-col gap-gutter-xs list-decimal pl-gutter-lg", {});
      for (const question of questions) {
        items.appendChild(el("li", "font-body text-body-md text-on-surface", { text: question }));
      }
      panel.planSections.appendChild(el("div", "glass-card rounded-lg border border-outline-variant p-gutter-md flex flex-col gap-gutter-sm", {}, [
        el("h3", "font-title text-title-md text-on-surface", { text: heading }),
        items,
      ]));
    }
    panel.plan.hidden = panel.planSections.children.length === 0;
  }

  function renderState() {
    panel.title.textContent = plan.title ? `Role: ${plan.title}` : "";
    const hasBrief = !!plan.brief && !!plan.scorecard;
    panel.empty.hidden = hasBrief;
    panel.approval.hidden = !hasBrief;
    panel.approve.hidden = !hasBrief || plan.approved;
    panel.editBtn.hidden = !hasBrief;
    panel.link.hidden = !plan.approved;

    if (hasBrief) {
      panel.approvalText.textContent = plan.approved
        ? "Approved. You can create an interview link and start collecting candidates."
        : "Not approved yet. Read everything, edit if you need to, then approve.";
      renderBrief();
      renderScorecard();
      renderPlan();
    } else {
      panel.brief.hidden = true;
      panel.scorecard.hidden = true;
      panel.plan.hidden = true;
      panel.edit.hidden = true;
    }
    // A link is only useful after approval; clear any earlier one when approval is lost.
    if (!plan.approved) panel.linkSlot.replaceChildren();
  }

  // ---- actions ----

  async function load() {
    try {
      plan = await employerJson(`/employer/brief/${roleId}`);
      renderState();
    } catch (error) {
      status.show(errorMessage(error), "error");
    }
  }

  async function generate() {
    panel.generate.disabled = true;
    status.show("Writing the brief and scorecard. This can take up to two minutes.", "info");
    try {
      plan = await employerJson(`/employer/generate/${roleId}`, { method: "POST" });
      renderState();
      status.show("Brief and scorecard written. Check them, then approve.", "ok");
    } catch (error) {
      status.show(errorMessage(error), "error");
    } finally {
      panel.generate.disabled = false;
    }
  }

  async function approve() {
    panel.approve.disabled = true;
    try {
      plan = await employerJson(`/employer/approve/${roleId}`, { method: "POST" });
      renderState();
      status.show("Approved. You can now create an interview link.", "ok");
    } catch (error) {
      status.show(errorMessage(error), "error");
    } finally {
      panel.approve.disabled = false;
    }
  }

  async function createLink() {
    panel.link.disabled = true;
    try {
      const link = await employerPost(`/employer/link/${roleId}`, "POST", {});
      panel.linkSlot.replaceChildren(
        el("div", "flex flex-col gap-gutter-sm rounded border border-glacier-border bg-glacier p-gutter-md", {}, [
          el("span", "font-label text-label-md text-on-glacier", { text: "Interview link (share it with your candidates)" }),
          el("span", "font-mono text-mono-sm text-on-glacier break-all", { text: link.url }),
          el("span", "font-body text-body-sm text-on-glacier", {
            text: `Valid for ${link.expires_in_hours || 72} hours, up to ${link.max_uses} uses.`,
          }),
        ]),
        el("button", "inline-flex items-center w-fit items-center gap-gutter-xs rounded-full bg-surface-container-lowest border border-outline-variant px-gutter-md py-gutter-xs font-label text-label-sm text-on-surface hover:bg-surface-container", {
          type: "button",
          onclick: async () => {
            try {
              await navigator.clipboard.writeText(link.url);
              status.show("Link copied.", "ok");
            } catch (e) {
              status.show("Could not copy automatically. Select the link and copy it.", "error");
            }
          },
        }, [
          el("span", "material-symbols-outlined text-label-lg", { "aria-hidden": "true", text: "content_copy" }),
          el("span", null, { text: "Copy link" }),
        ]),
      );
      status.show("Interview link created.", "ok");
    } catch (error) {
      status.show(errorMessage(error), "error");
    } finally {
      panel.link.disabled = false;
    }
  }

  // ---- editing ----

  // One multi-line box per list. Text is split on newlines; blanks are dropped by the server.
  function textBox(key, label, value) {
    const area = el("textarea", "w-full rounded bg-surface-container-lowest border border-outline-variant px-gutter-md py-gutter-sm font-body text-body-md text-on-surface focus:border-accent focus:ring-2 focus:ring-accent/30 focus:outline-none", {
      rows: Math.min(8, Math.max(3, (value || []).length + 1)),
      "data-key": key,
    });
    area.value = (value || []).join("\n");
    return el("label", "flex flex-col gap-gutter-xs", {}, [
      el("span", "font-label text-label-md text-on-surface", { text: label }),
      area,
    ]);
  }

  function openEditor() {
    panel.editFields.replaceChildren(
      textBox("__summary", "Summary", [plan.brief.summary]),
      ...LISTS.map(([key, heading]) => textBox(key, heading, plan.brief[key])),
    );
    panel.edit.hidden = false;
    panel.edit.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function closeEditor() {
    panel.edit.hidden = true;
    panel.editFields.replaceChildren();
  }

  // Collect the boxes back into the shape the PUT route expects.
  function readEditor() {
    const values = {};
    for (const area of panel.editFields.querySelectorAll("textarea[data-key]")) {
      values[area.dataset.key] = area.value.split("\n").map((line) => line.trim()).filter(Boolean);
    }
    return {
      brief: {
        ...plan.brief,
        // The summary is one paragraph, not a list.
        summary: (values.__summary || []).join(" ").trim() || plan.brief.summary,
        responsibilities: values.responsibilities || [],
        must_haves: values.must_haves || [],
        nice_to_haves: values.nice_to_haves || [],
        deal_breakers: values.deal_breakers || [],
        unknowns: values.unknowns || [],
      },
      // The scorecard is sent back unchanged: editing weights and questions lives on the intake form
      // and in the generated question plan, so a text edit here cannot break their structure.
      scorecard: plan.scorecard,
    };
  }

  async function save() {
    panel.save.disabled = true;
    try {
      plan = await employerJson(`/employer/brief/${roleId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readEditor()),
      });
      closeEditor();
      renderState();
      status.show("Saved. The approval was cleared, so approve again.", "ok");
    } catch (error) {
      status.show(errorMessage(error), "error");
    } finally {
      panel.save.disabled = false;
    }
  }

  panel.generate.addEventListener("click", generate);
  panel.approve.addEventListener("click", approve);
  panel.link.addEventListener("click", createLink);
  panel.editBtn.addEventListener("click", openEditor);
  panel.save.addEventListener("click", save);
  panel.cancel.addEventListener("click", closeEditor);

  load();
})();
