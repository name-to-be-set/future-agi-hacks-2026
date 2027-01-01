# Agent Workflow & Testing Rules

## 1. Mandatory Planning Before Building
- **Never write or modify code immediately.** Before building any feature, component, or fix, present a structured implementation plan.
- **Compare Alternatives:** For every task, list at least 2–3 viable technical approaches or libraries, briefly compare their pros, cons, and trade-offs, and state which option you recommend and why.
- **Wait for Approval:** Stop and ask for explicit user confirmation before creating or editing files, unless I explicitly tell you to skip planning for that prompt.

## 2. Mandatory Button & Interactive UI Testing
- Whenever you create, modify, or wire up **any button or interactive UI trigger**, you must immediately test it before marking the task complete.
- **Automated Verification:** Write and run an automated test (using Playwright, Cypress, React Testing Library, or a headless browser/DOM test matching the project stack) that verifies:
  1. The button renders visibly and is enabled (or properly disabled when expected).
  2. Clicking the button triggers the intended action, state change, navigation, or API call.
  3. Edge cases (loading states, double-clicks, or error responses) are handled cleanly.
- **Proof of Test:** Run the test suite in the terminal and include the passing test output in your response. If no UI test framework is installed yet, propose setting one up during the planning step.
## 3. Existing Codebase Discovery & Reuse
- **Read Before Writing:** Before creating any new file, component, or utility function, search the repository to see if similar logic, styles, or helpers already exist. Reuse and extend existing code instead of duplicating it.
- **Follow Existing Conventions:** Match the project's established folder structure, naming conventions, state management patterns, and styling approach (e.g., Tailwind utility classes vs. CSS modules).
- **No Unapproved Dependencies:** Do not install new npm/pip packages without explaining why existing dependencies cannot handle the task during the planning phase.

## 4. Safe Edits & Regression Prevention
- **Minimal Diffs:** Only modify lines directly relevant to the task. Do not reformat, rename, or refactor unrelated code in the same file.
- **Protect Existing Behavior:** Before editing shared components, API endpoints, or database schemas, check where else they are imported across the codebase so existing features do not break.
- **Run Existing Checks:** After making changes, run the project's existing linter, type-checker, and test suite (e.g., `npm run lint`, `npm run typecheck`, `pytest`) alongside your new button tests to confirm zero regressions.
- **Environment & Secrets Safety:** Never read, print, modify, or commit `.env` files, API keys, or credentials. If a new environment variable is needed, add a placeholder to `.env.example` and ask the user to set the real value.
before creating any new switch or creationg any neew frontenfd thing match it with nearby themes aand colour also match it with every page there is present
