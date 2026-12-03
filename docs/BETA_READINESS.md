# Student CLI beta readiness (Session XXIV)

This is a scope and evidence checklist, not permission to publish. The product
remains a Windows source preview. The older [release-readiness assessment](RELEASE_READINESS.md)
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

## Readiness matrix

| Area | Status | Evidence and remaining condition |
|---|---|---|
| Offline student functionality | VERIFIED | Synthetic installed-CLI journey covers snapshot inspection, review, source failure, comparison, board revisions, workspace, plan, exports and recovery. |
| Command usability | NEEDS WORK | Help and guide sequences improved; user observation with first-time students has not occurred. |
| Windows packaging and installation | VERIFIED | Wheel build, isolated install and entry-point checks are CI gates; record exact Session XXIV results in the PR. |
| Documentation | NEEDS WORK | First-use path and recovery guidance are current; historical release documents still contain dated assessments. |
| Security and privacy | VERIFIED | Synthetic offline paths use scrubbed environment, null keyring, fixed errors, private-value defaults and exclusive publication. This is bounded offline evidence. |
| Python compatibility | VERIFIED | Windows 3.11, 3.12 and 3.13 are the supported test matrix; exact results belong in the PR. |
| Live provider validation | DEFERRED | Prohibited for Session XXIV. Kennesaw State University remains the sole previously validated institution; current behavior requires a separately authorized supervised check. |
| Distribution publication | BLOCKED | Owner approval, version/release process, current index-name verification and publication checks are separate decisions. No package, release or tag is created here. |
| macOS/Linux support | NOT APPLICABLE | This Windows-only preview does not claim those platforms. |

## Prioritized backlog

1. Observe a first-time Windows student completing installation, capture and
   offline review; address concrete confusion found during that test.
2. With separate owner authorization, perform bounded supervised provider
   validation against the supported institution before claiming a release.
3. Before publication, re-check distribution naming, dependency advisories,
   artifact provenance and release instructions against the actual candidate.
4. Keep dated release assessments as history; consolidate them only when the
   owner schedules a release-preparation task.

Passing offline tests establishes that the saved-file workflows and packaging
behave as tested. It does not establish institutional compatibility or stable
release readiness.
