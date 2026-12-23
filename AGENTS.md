# Large data files and token budget

This repository contains large generated audit artifacts and raw fixture data
(multiple MB each) under `docs/audit/` and `fixtures/`. Reading them wholesale
inflates context and token cost dramatically.

Rules for agents working in this repository:

- Do not read large files (roughly >100 KB) or generated JSON artifacts unless
  the user explicitly asks for that file or the task strictly requires its
  content.
- Prefer the small Markdown reports, summaries, scripts, and source code next
  to the artifact.
- When a large JSON file is genuinely needed, query only the required fields
  with Python/jq-style code instead of dumping the whole file.
- `.rgignore` excludes the main large generated artifacts from repository-wide
  search. If a search result is missing from `docs/audit/` or `fixtures/`, check
  there explicitly rather than broadening the search blindly.
- Audit artifacts are historical evidence. Do not delete or rewrite them unless
  the user explicitly requests cleanup.

Test dependency: `tests/test_portfolio_risk.py` loads
`docs/audit/wp_a_dependency_results_v2.json`. Keep that file present.
