# Student CLI beta readiness (Session XXV)

This is a scope and evidence checklist, not permission to publish. The product
remains a Windows source preview. The [fictional demonstration](../examples/fictional/README.md)
and [evaluation protocol](FIRST_TIME_STUDENT_EVALUATION.md) make independent
student testing possible, but no independent participant has been observed.
The older [release-readiness assessment](RELEASE_READINESS.md)
records historical packaging decisions; its 2026-11-28 command and package
facts should not be read as the current command inventory.

## Command inventory and first-use paths

The public root offers `setup`, `diagnostics`, `overview`, `guide`, `snapshot`,
`auth`, `courses`, `assignments`, `grades`, `announcements`, `syllabus`,
`calendar`, `quizzes`, `discussions`, `content`, `student`, `study`, `academic`,
`validate`, and `agent skill`. Run `d2l --help` and `d2l GROUP --help` for the
actual flags. Live read-only provider commands are `overview`, `snapshot`
capture, `courses`, `assignments`, `grades`, `announcements`, `syllabus`,
`calendar`, `quizzes`, `discussions`, `content`, `academic search`, and
`student overview`/`briefing`. `auth login` launches a browser for manual
SSO/MFA; `auth status` checks the stored session. All `snapshot` subcommands,
`student review`/`packet`/`workflow`/`workspace`, all `study` commands,
`guide`, `setup`, `diagnostics`, and `validate` are local. `agent skill generate`
writes only with its explicit output option; its preview is local.

The [machine interface](MACHINE_INTERFACE.md) lists versioned JSON contracts;
this session changes no envelope, flag, default or exit code. Human help text
now marks live and offline command families. The guide prints inert templates;
the login and capture templates themselves require provider access when a
student explicitly runs them.

## Confirmed student friction and changes

| Finding from executed journey | Change |
|---|---|
| Root help did not clearly distinguish live `snapshot` capture from offline `snapshot inspect`/`compare`. | Help now names both paths. |
| `student` help mixed live summaries and saved-file reports. | Help now identifies the live and offline subcommands. |
| `guide study-board` searched the original board after `study add` wrote a new revision. | Search now names the new revision containing the action. |
| Guide capture templates omitted the manual login prerequisite. | Getting-started and snapshots topics now put `auth login` before capture. |
| Saved-file failures supplied fixed codes but little immediate recovery guidance. | Human stderr adds fixed hints for selected common codes; JSON stderr and exit behavior stay unchanged. |
| A short offline path was buried below installation text. | README now gives a first-use path with live and offline steps separated. |

## Current readiness matrix

| Area | Status | Evidence and remaining condition |
|---|---|---|
| Offline product readiness | VERIFIED | The checked-in fictional snapshots and board chain are validated, and an installed-CLI dry run covers evidence, planning, privacy and exports. This is offline evidence only. |
| First-time student usability | PENDING HUMAN VALIDATION | Participant tasks and observer criteria are prepared; no independent participant, completion rate or feedback exists. |
| Windows installation readiness | VERIFIED | Windows 3.11–3.13 remain the test matrix; exact Session XXV wheel, install and CI results are recorded in the PR. |
| Documentation readiness | NEEDS WORK | Current entry points, demo and safe-sharing guidance are linked and checked; comprehension still needs an independent student evaluation. Dated assessments remain historical. |
| Privacy and security readiness | VERIFIED | Fictional offline tests verify grade/note opt-ins, raw-file warnings, path-free errors and exclusive output. Live-provider behavior is outside this result. |
| Live provider compatibility | DEFERRED | Requires a separate owner-approved, bounded supervised check of an exact candidate commit; see [protocol](SESSION_XXV_PROVIDER_PROTOCOL.md). |
| Distribution readiness | BLOCKED | Current `0.1.0` metadata and older annotated tag require an owner version decision before a new release candidate; see [audit](SESSION_XXV_RELEASE_AUDIT.md). |
| Stable release readiness | BLOCKED | Independent student usability, supervised provider evidence, version choice and publication gates are outstanding. Passing CI alone is insufficient. |
| macOS/Linux support | NOT APPLICABLE | This Windows-only preview makes no support claim for those platforms. |

## Prioritized backlog

1. Run the prepared fictional offline evaluation with one independent Windows
   student and fix only observed confusion. Do not require live account access.
2. Ask the owner to choose a new candidate version because the existing
   annotated `v0.1.0` tag points to older source. Do not move it.
3. Request separate approval for the narrow supervised provider protocol on
   an exact candidate commit before making any current compatibility claim.
4. At a later approved release candidate, recheck PyPI naming, advisories,
   artifact provenance, notes and install behavior against that exact commit.

Passing offline tests establishes that the saved-file workflows and packaging
behave as tested. It does not establish institutional compatibility or stable
release readiness.
