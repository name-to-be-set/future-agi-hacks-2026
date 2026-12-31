// common.js
// Shared helper for the redesigned (Stitch) pages: the employer token, JSON calls and small DOM helpers.
// It exists so each page does not repeat token handling. The token is kept in this browser only.
// It mirrors frontend/common.js, which the old pages still use.

// Fetch an employer API path. If the server answers 401, ask for the token once and try again.
async function employerFetch(path, options = {}) {
  const send = () => fetch(path, {
    ...options,
    headers: { ...(options.headers || {}), "X-Employer-Token": localStorage.getItem("employer_token") || "" },
  });
  let response = await send();
  if (response.status === 401) {
    const token = prompt("Enter the employer access token (EMPLOYER_TOKEN from the server settings):");
    if (token) {
      localStorage.setItem("employer_token", token.trim());
      response = await send();
    }
  }
  return response;
}

// Read a JSON reply and throw a readable error for failed requests.
async function employerJson(path, options = {}) {
  const response = await employerFetch(path, options);
  let data = {};
  try { data = await response.json(); } catch (e) { /* no JSON body */ }
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong (" + response.status + ").");
  return data;
}

// POST/PUT a JSON body to an employer API path. Returns the parsed reply.
async function employerPost(path, method, body) {
  return employerJson(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
}

// Small DOM helper: create an element with text (always textContent, never innerHTML).
function h(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

// Build an element from a class string, with optional attributes. Children are appended in order.
// Attributes and text are set through the DOM, never parsed as HTML.
// A function-valued attribute (onclick, onchange) is assigned as a property: setAttribute would
// stringify it into an inline handler body, which silently does nothing when the element is clicked.
function el(tag, className, attrs, children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  for (const [name, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined) continue;
    if (name === "text") node.textContent = value;
    else if (name.startsWith("on") && typeof value === "function") node[name] = value;
    else node.setAttribute(name, value);
  }
  for (const child of children || []) {
    if (child === null || child === undefined) continue;
    node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}

// Read one query parameter, e.g. ?role=12 on ?role-scoped pages.
function param(name) {
  return new URLSearchParams(location.search).get(name);
}

// The role this page works on. Sends the user back to "My roles" when no role was chosen.
function requireRole() {
  const id = param("role");
  if (!id || !/^\d+$/.test(id)) {
    location.replace("../my-roles/MyRoles.html");
    return null;
  }
  return id;
}

// A reusable status line for the page: shows progress, success or a readable failure.
function makeStatus() {
  let box = document.getElementById("page-status");
  if (!box) {
    box = el("div", "fixed left-1/2 bottom-gutter-lg z-50 -translate-x-1/2 hidden max-w-xl px-gutter-lg py-gutter-md rounded-lg border shadow-lg font-body text-body-md", { id: "page-status", role: "status" });
    document.body.appendChild(box);
  }
  return {
    show(text, kind = "info") {
      const tone = kind === "error"
        ? "bg-error text-on-error border-error"
        : kind === "ok"
          ? "bg-success text-on-success border-success"
          : "bg-hero-surface text-on-hero-surface border-accent";
      box.className = `fixed left-1/2 bottom-gutter-lg z-50 -translate-x-1/2 max-w-xl px-gutter-lg py-gutter-md rounded-lg border shadow-lg font-body text-body-md ${tone}`;
      box.textContent = text;   // textContent: server text is never parsed as HTML
      box.classList.remove("hidden");
    },
    hide() { box.classList.add("hidden"); },
  };
}

// Turn a failed call into a readable line. Network problems are described in plain words.
function errorMessage(error) {
  if (error && error.message) return error.message;
  return "Could not reach the server. Is it running?";
}

// The stage pills on the candidates page are built from the server's own labels, in its order.
const STAGE_ORDER = ["interviewed", "in_review", "shortlisted", "physical_interview", "offer", "closed"];
