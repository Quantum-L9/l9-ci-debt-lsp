# ADR-LSP-026: A finding is shown once, and only to a reader who sees it
- Status: Accepted (by merging the change that adds it)
- Date: 2026-12-26
## Context
The server sent `diagnostic_shown` for every finding of every publication, so an
unrelated edit counted the same finding again. `l9-debt-lsp-check` starts a
server per check, which made two more errors: it counted old findings its reader
never sees, because a hosted agent is shown only the findings on the lines it
changed; and it could never report a correction, because no earlier publication
was remembered. Measured on 1.4.0 with the published pack, one warning added and
then fixed over five checks: 12 shown, 0 resolved.
## Decision
- One tracker compares consecutive publications of a document. It names what is
  newly shown (`diagnostic_shown`) and what was resolved (`rule_outcome`).
- A one-shot client announces its document (`l9/telemetry/oneShotDocument`)
  before opening it, with the lines its reader is shown when it knows them.
- For those documents alone the last publication's attribution is kept under
  `<state root>/outcome-baselines/`: rule, finding and pack ids and a count per
  rule. No source, no path; the document is named by its hashed identity. It is
  written only under granted consent, never sent, and removed after 30 days.
- A finding is counted as resolved only if it was shown.
## Consequences
- `diagnostic_shown` now means "a finding a reader newly saw". Counts from
  1.4.0 and earlier are higher and are not comparable; `lsp_version` on each
  event separates them.
- Counting is per rule, as before: one finding exchanged for another of the same
  rule in a single edit reports neither.
- No event schema, pack protocol or consent rule changes.
