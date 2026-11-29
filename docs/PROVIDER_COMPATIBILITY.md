# Provider compatibility matrix

One page that states, per feature, what is **implemented**, how it is tested, and
what is still **unverified** against a real Brightspace tenant. It summarizes and
links the detailed documents ([PROVIDER_NOTES](PROVIDER_NOTES.md),
[ACTIVITIES](ACTIVITIES.md), [M3 readiness](M3_PROVIDER_VALIDATION_READINESS.md),
[SNAPSHOT](SNAPSHOT.md)); where they disagree, those documents are authoritative.

Evidence classes (a passing offline test never upgrades a class):

* **Provider-verified** – observed against an authorized tenant (historical
  reconnaissance; see PROVIDER_NOTES). Only one institution's deployment
  (Kennesaw State University) has ever been used.
* **Offline-tested** – exercised only with fictional fixtures and mocked transport.
* **Experimental / proposed** – route or field contract unknown; not recommended
  for live use.

| Feature | Command(s) | Route family | Evidence class | Known unverified points |
| --- | --- | --- | --- | --- |
| Courses | `courses list`, `courses resolve` | `/d2l/le/manageCourses/api/mycourses` (JSON) | Provider-verified at one institution; resolver offline-tested | Other tenants; pagination of very large enrollments |
| Assignments | `assignments list/overview/dashboard` | `/d2l/lms/dropbox/user/folders_list.d2l` (HTML) | Provider-verified at one institution; due-date parsing offline-tested | Page-size control is POST-backed; no GET pagination found, so a long list may be truncated (reported as `potentially_truncated`); no verified timezone for dates; availability and feedback fields not modelled |
| Displayed grades | `grades list/overview` | `/d2l/lms/grades/my_grades/main.d2l` (HTML) | Provider-verified at one institution | No verified total or end marker (completeness always `unknown`); rows have no provider identity; no final grade or average is ever calculated; feedback text not read |
| Announcements | `announcements list/overview` | `/d2l/lms/news/main.d2l` (HTML) | Provider-verified at one institution | No verified timestamps, so no newest-first claim; completeness `unknown`; detail pages are never followed |
| Snapshot / overviews | `snapshot`, `overview`, `student overview` | composition of the above | Offline-tested | Inherits every limit above; counts are observed, not totals |
| Version discovery | internal | `/d2l/api/versions/` | Offline-tested | Advertised versions do not prove a browser session is accepted at a route |
| Content tree | `content tree` | `/d2l/api/le/{v}/{org}/content/toc` | Offline-tested (documented route) | Browser-session acceptance; TOC visibility rules may omit content; empty means unknown, not "none" |
| Syllabus find/fetch | `syllabus find/fetch` | TOC route, then file topic route | Offline-tested | One live fetch never independently confirmed; PDF checked by signature only; file-route side effects unknown |
| Calendar | `calendar list/upcoming` | LE 1.82 `myEvents`; LE 1.94 `myEventsWithOccurrences` | Experimental, offline-tested | Window inclusivity; occurrence paging; recurrence expansion only where the occurrence route exists |
| Quizzes | `quizzes list/attempts` | LE 1.82 quizzes and attempts; `whoami` | Experimental, offline-tested | Whether students may call the attempts route; whether `whoami` identifier equals attempt `UserId`; scores never shown |
| Discussions | `discussions forums/topics/posts` | discussion routes in ACTIVITIES.md | Experimental, offline-tested | **Whether reading posts marks them read** (hence the mandatory `--acknowledge-read-state-risk`); completeness only after an observed empty page |
| Attachments / module files | none | none | **Not implemented** | Verified route, visibility and file semantics; see [ATTACHMENT_DOWNLOAD_DESIGN](ATTACHMENT_DOWNLOAD_DESIGN.md) |
| Official final grade, assignment details, grade feedback, unread counts | none | none | **Not implemented** | No verified route or field contract |

The cross-course commands `grades overview`, `assignments dashboard`, `announcements overview` and `student overview` (see docs/ACADEMIC_VIEWS.md) are compositions of the same reads and carry exactly the limits of the rows above.

Synthetic fuzzing, completeness-principle and performance guards for these features are
summarized in [RELIABILITY.md](RELIABILITY.md); they are offline evidence only and do not
change any evidence class above.

## Tenant variation

Brightspace versions, enabled tools, theming and permission policies differ by
institution. HTML-backed features (assignments, grades, announcements) depend on
server-rendered markup; a markup change makes the parser fail closed with
`ProviderEndpointChangedError` rather than guess. Behavior at any other
institution is untested.

## Pagination and completeness

| Source | What is known | Reported as |
| --- | --- | --- |
| Assignments | One server page; page-size ceiling observed | `potentially_truncated` / `below_page_size_boundary` / `unknown` |
| Grades | Single table, no end marker | `unknown` |
| Announcements | Listing, no end marker | `unknown` |
| Content TOC | Hierarchy, no completeness field | `unknown` |
| Calendar / quizzes / discussions | Paging undefined or partially modelled | `complete` flag false when a page boundary was seen |

A list that is empty and `success` means "the provider returned zero rows", never
"there is nothing". A failed read is reported as failed.

## What a future validation session must establish

Authorized, owner-operated, read-only, one request per item, each separately
approved (see the M1 plan and M3 readiness gates): version advertisement for the
tenant; session acceptance at each authenticated route; field shapes for TOC and
file routes with a synthetic course; whether grade/announcement/assignment lists
expose any end marker or pagination; whether GET reads of discussions change
read state; quiz identity semantics. Until then, every row above keeps its class.
