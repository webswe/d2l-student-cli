# Proposed supervised provider check after Session XXV

**DEFERRED. No live validation was authorized or performed in Session XXV.**
This proposal narrows the existing [validation protocol](VALIDATION_PROTOCOL.md)
and [inventory](COMPATIBILITY_EVIDENCE.md); it adds no route or permission.
Offline test success is not evidence that the present Brightspace deployment
still matches the parser.

Before any request, the owner must separately approve a written record with:

- The exact **40-character candidate commit SHA** to run, verified by
  `git rev-parse HEAD` against the approved source. A branch name or old
  `v0.1.0` tag is insufficient. No SHA is preapproved by this document.
- The previously supported institution, recorded in evidence only as a tenant
  alias; an owner-selected course ID with deliberately fictional test content;
  the exact command and route family; and who will operate the browser.
- Explicit permission for manual `d2l auth login`, including its one existing
  read-only session-verification request, and for **one** assignment-list read.
  Any `auth status` request, second course, retry, fallback, pagination request,
  or other feature needs a new scope and request budget.
- Consent to retain only the closed, redacted fields in the
  [compatibility evidence model](COMPATIBILITY_EVIDENCE.md). No raw stdout,
  provider response, screenshots, identifiers, titles, grades, bodies, URLs,
  cookies or session material may enter the evidence record or an issue.

Proposed feature command, after approval and manual authentication:

```text
d2l assignments list --course OWNER_SELECTED_COURSE_ID --json --include-completeness
```

The route family is the existing assignment-list read
`/d2l/lms/dropbox/user/folders_list.d2l`. The request budget for this feature
is one provider read and zero version-discovery requests, as specified by the
built-in inventory. The operator observes the output privately and records
only response/status class, parser outcome, whether expected fields appeared,
count category and completeness markers. An empty successful read, a failed
read and unknown completeness must remain distinct. A saved assignment's
submission string is not verified academic completion.

The owner manually completes SSO/MFA in the existing browser flow; no script
automates it. Stop immediately on an unexpected redirect or status, auth
prompt, rate limit, permission denial, suspected read-state effect, unexpected
route, need for another request, or withdrawn approval. Do not probe adjacent
routes or retry. The selected command is read-only; this protocol does not
authorize file retrieval or modification.

After the observation, close the browser/session context. The CLI has no
`logout` command; the owner decides whether to remove its Windows Credential
Manager entry using the documented manual procedure. Keep any local working
notes private, reduce them to the approved redacted evidence fields, and delete
temporary raw output. If the route failed or completeness is uncertain,
record that status; do not replace it with “no assignments.” Any follow-up
fixture or implementation change uses fictional data and repeats offline CI.
