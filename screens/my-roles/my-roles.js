// my-roles.js
// Renders the employer's roles on the "My roles" page and creates interview links.
// It exists because the page is a list of real roles, not the fixed sample cards from the design.
// Every count on the card comes from GET /employer/roles; no candidate names or text are shown.

(function () {
  const list = document.getElementById("roles-list");
  const loading = document.getElementById("roles-loading");
  const empty = document.getElementById("roles-empty");
  const status = makeStatus();

  // The stage breakdown inside the counts line, e.g. "(Interviewed: 2, Shortlisted: 1)".
  function countsText(role, stageLabels) {
    const stages = STAGE_ORDER
      .filter((stage) => (role.counts[stage] || 0) > 0)
      .map((stage) => `${stageLabels[stage] || stage}: ${role.counts[stage]}`);
    let text = `${role.candidates} finished interview(s)`;
    if (stages.length) text += ` (${stages.join(", ")})`;
    text += `. ${role.slots} interview time(s) published. ${role.links} interview link(s) made.`;
    return text;
  }

  // One shortcut link on a card. The role id travels in the query string.
  // The "review and approve" link is the one the design highlights, so it gets the glacier pill.
  function shortcut(href, icon, label, primary) {
    const skin = primary
      ? "bg-glacier text-on-glacier border border-glacier-border hover:opacity-90 transition-opacity duration-state-change ease-state-change"
      : "bg-surface-container-lowest border border-outline-variant text-on-surface hover:bg-surface-container transition-colors duration-state-change ease-state-change";
    return el("a", `inline-flex items-center gap-gutter-xs rounded-full ${skin} px-gutter-md py-gutter-xs font-label text-label-sm`, {
      href,
      "data-design-text-token": "label-sm",
    }, [
      el("span", `material-symbols-outlined text-label-lg${primary ? " text-on-glacier" : " text-on-surface-variant"}`, { "aria-hidden": "true", text: icon }),
      el("span", null, { text: label }),
    ]);
  }

  // Where the created link is shown, with a Copy button so it can be shared.
  function linkResult(box, url) {
    box.replaceChildren(
      el("div", "flex flex-wrap items-center gap-gutter-sm rounded border border-glacier-border bg-glacier px-gutter-md py-gutter-sm", {}, [
        el("span", "font-mono text-mono-sm text-on-glacier break-all", { text: url }),
      ]),
      el("button", "inline-flex items-center gap-gutter-xs rounded-full bg-surface-container-lowest border border-outline-variant px-gutter-md py-gutter-xs font-label text-label-sm text-on-surface hover:bg-surface-container", {
        type: "button",
        onclick: async () => {
          try {
            await navigator.clipboard.writeText(url);
            status.show("Link copied. Share it with your candidates.", "ok");
          } catch (e) {
            status.show("Could not copy automatically. Select the link and copy it.", "error");
          }
        },
      }, [
        el("span", "material-symbols-outlined text-label-lg", { "aria-hidden": "true", text: "content_copy" }),
        el("span", null, { text: "Copy" }),
      ]),
    );
  }

  function card(role, stageLabels) {
    const q = `?role=${encodeURIComponent(role.id)}`;
    const box = el("article", "glass-card rounded-lg border border-outline-variant p-gutter-lg flex flex-col gap-gutter-md");
    const linkSlot = el("div", "flex flex-col gap-gutter-sm");

    const linkButton = el("button", "inline-flex items-center justify-center gap-gutter-xs rounded-full bg-accent text-on-accent px-gutter-lg py-gutter-sm font-label text-label-md shadow-sm transition-transform duration-state-change ease-state-change hover:-translate-y-0.5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent", {
      type: "button",
    }, [
      el("span", "material-symbols-outlined text-title-md", { "aria-hidden": "true", text: "link" }),
      el("span", null, { text: "Create interview link" }),
    ]);

    // A role that has not been approved cannot get a link; the server refuses it too (409).
    if (!role.approved) {
      linkButton.disabled = true;
      linkButton.className = "inline-flex items-center justify-center gap-gutter-xs rounded-full bg-accent text-on-accent px-gutter-lg py-gutter-sm font-label text-label-md opacity-50 cursor-not-allowed";
      linkButton.title = "Approve the brief and scorecard first.";
    } else {
      linkButton.addEventListener("click", async () => {
        linkButton.disabled = true;
        try {
          const link = await employerPost(`/employer/link/${role.id}`, "POST", {});
          linkResult(linkSlot, link.url);
          status.show(`Interview link made. It can be used ${link.max_uses} times.`, "ok");
        } catch (error) {
          status.show(errorMessage(error), "error");
          linkButton.disabled = false;
        }
      });
    }

    // The design puts the button on its own row at the bottom of the card, full width.
    const footer = el("div", "pt-gutter-sm border-t border-outline-variant flex flex-col gap-gutter-sm", {}, [
      linkButton,
      linkSlot,
    ]);

    box.append(
      el("div", "flex flex-col gap-gutter-md", {}, [
        el("div", "flex flex-wrap items-center justify-between gap-gutter-sm", {}, [
          el("h2", "font-title text-title-lg text-on-surface", { text: role.title, "data-design-text-token": "title-lg" }),
          el("span", role.approved
            ? "inline-flex items-center rounded-full bg-pine text-on-pine border border-pine-border px-gutter-md py-gutter-xs font-label text-label-sm"
            : "inline-flex items-center rounded-full bg-frost text-on-frost border border-frost-border px-gutter-md py-gutter-xs font-label text-label-sm",
            { text: role.approved ? "Approved" : "Not approved yet", "data-design-text-token": "label-sm" }),
        ]),
        el("p", "font-body text-body-sm text-on-surface-variant tabular-nums", { text: countsText(role, stageLabels), "data-design-text-token": "body-sm" }),
        el("div", "flex flex-wrap items-center gap-gutter-xs", {}, [
          shortcut(`../role-brief-scorecard/RoleBriefScorecard.html${q}`, role.approved ? "description" : "fact_check",
            role.approved ? "Brief and scorecard" : "Review and approve the brief", !role.approved),
          shortcut(`../candidates/Candidates.html${q}`, "group", "Candidates and scorecards"),
          shortcut(`../interview-times/InterviewTimes.html${q}`, "calendar_month", "Interview times"),
          shortcut(`../calibration/Calibration.html${q}`, "tune", "Calibration"),
          shortcut(`../review-queue/ReviewQueue.html${q}`, "rate_review", "Review queue"),
          shortcut(`../audit-log/AuditLog.html${q}`, "history", "Audit log"),
        ]),
      ]),
      footer,
    );
    return box;
  }

  // The four numbers in the summary row, straight from the same list the cards come from.
  function metrics(roles) {
    const total = roles.length;
    const approved = roles.filter((role) => role.approved).length;
    const finished = roles.reduce((sum, role) => sum + (role.candidates || 0), 0);
    const links = roles.reduce((sum, role) => sum + (role.links || 0), 0);
    const values = {
      "metric-total": total,
      "metric-approved": approved,
      "metric-finished": finished,
      "metric-links": links,
    };
    for (const [id, value] of Object.entries(values)) {
      const node = document.getElementById(id);
      if (node) node.textContent = String(value);
    }
  }

  async function load() {
    try {
      const data = await employerJson("/employer/roles");
      list.replaceChildren();
      metrics(data.roles);
      if (!data.roles.length) {
        empty.hidden = false;
        return;
      }
      for (const role of data.roles) list.appendChild(card(role, data.stage_labels));
    } catch (error) {
      list.replaceChildren(
        el("p", "font-body text-body-md text-error", { text: errorMessage(error) }),
      );
    } finally {
      loading.remove();
    }
  }

  load();
})();
