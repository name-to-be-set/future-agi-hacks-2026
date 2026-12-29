// common.js
// Shared helper for the employer pages: sends the employer access token with every request.
// It exists so each page does not repeat token handling. The token is kept in this browser only.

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

// Navigation bar for the employer pages: My roles, and (when a role is open) that role's pages.
// Pages call employerNav(roleId) themselves, so candidate pages never show it.
function employerNav(roleId) {
  const nav = document.createElement("nav");
  nav.className = "employer-nav";
  const links = [["/app/roles.html", "My roles"], ["/app/intake.html", "New role"]];
  if (roleId) {
    const q = "?role=" + encodeURIComponent(roleId);
    links.push(["/app/brief.html" + q, "Brief and scorecard"], ["/app/dashboard.html" + q, "Candidates"],
      ["/app/slots.html" + q, "Interview times"], ["/app/calibration.html" + q, "Calibration"],
      ["/app/reviews.html" + q, "Review queue"], ["/app/audit.html" + q, "Audit log"]);
  }
  links.forEach(([href, text]) => {
    const a = document.createElement("a");
    a.href = href; a.textContent = text;
    if (location.pathname + location.search === href || location.pathname === href) a.className = "here";
    nav.appendChild(a);
  });
  const header = document.querySelector("header.topbar");
  if (header) header.insertAdjacentElement("afterend", nav); else document.body.prepend(nav);
}

// Small DOM helper: create an element with text (always textContent, never innerHTML).
function h(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}
