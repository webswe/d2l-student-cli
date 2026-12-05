"""d2l-cli entry point.

Phase 1: ``auth login``, ``auth status``, and ``courses list`` (with
``--json``). Phase 2B/3B: ``assignments list --course <id>`` (with
``--json`` and optional due dates). ``assignments overview`` composes those
existing read-only course and assignment paths across courses. Phase 5C adds
``grades list --course <id>`` over the verified display-only grade model.
``announcements list --course <id>`` exposes the course-scoped, sanitized
News listing service. The root ``overview`` command composes existing course,
Assignment, Grades, and Announcements services without adding an endpoint. See
docs/THREAT_MODEL.md and docs/PROVIDER_NOTES.md for the security model and the
reconnaissance each provider builds on.

Layering (see the Phase 1 design report for the full picture):

    BrowserAuth -> SessionBridge -> D2LHttpClient (GET-only)
        -> BrightspaceCourseProvider -> CourseService -> CLI / JSON
        -> BrightspaceAssignmentProvider -> AssignmentService -> CLI / JSON
        -> BrightspaceGradeProvider -> GradeService -> CLI / JSON
        -> BrightspaceAnnouncementProvider -> AnnouncementService -> CLI / JSON

This module wires those layers together and formats output. It never
constructs raw provider requests or knows the raw ``mycourses`` JSON shape
or the Assignment-list HTML structure itself -- those stay inside
``d2l_cli.providers.brightspace_courses``/``brightspace_assignments``.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer

from d2l_cli.academic_overview_service import (
    AcademicCourseOverview,
    AcademicOverviewResult,
    AcademicOverviewService,
)
from d2l_cli.academic_search import (
    DEFAULT_LIMIT as SEARCH_DEFAULT_LIMIT,
)
from d2l_cli.academic_search import (
    DEFAULT_SEARCH_SOURCES,
    SEARCH_SOURCES,
    render_search,
    run_search,
    search_json,
)
from d2l_cli.academic_search import (
    MAX_LIMIT as SEARCH_MAX_LIMIT,
)
from d2l_cli.academic_search import (
    is_partial as search_is_partial,
)
from d2l_cli.academic_search import (
    is_total_failure as search_is_total_failure,
)
from d2l_cli.academic_views import (
    DEFAULT_ITEMS_PER_COURSE,
    MAX_DASHBOARD_LIMIT,
    MAX_ITEMS_PER_COURSE,
    STUDENT_SOURCES,
    ViewFilters,
    announcements_overview_json,
    assignments_dashboard_json,
    grades_overview_json,
    render_view_markdown,
    render_view_text,
    student_overview_json,
    view_is_partial,
    view_is_total_failure,
)
from d2l_cli.agent_skill import SKILL_TEXT, generate_skill
from d2l_cli.announcement_sanitizer import sanitize_plain_text
from d2l_cli.announcement_service import AnnouncementService
from d2l_cli.assignment_overview_service import (
    AssignmentOverviewItem,
    AssignmentOverviewResult,
    AssignmentOverviewService,
    CourseAssignmentCompleteness,
)
from d2l_cli.assignment_plan import assignments_plan_json
from d2l_cli.assignment_service import AssignmentService
from d2l_cli.auth_service import AuthService, AuthState
from d2l_cli.browser_auth import BrowserAuth
from d2l_cli.calendar_service import (
    CalendarService,
    format_instant,
    make_window,
    upcoming_window,
)
from d2l_cli.client.errors import D2LError, SSOLoginFailedError
from d2l_cli.client.http import D2LHttpClient
from d2l_cli.compat_evidence import (
    EvidenceError,
    compatibility_report,
    load_evidence,
    render_report_text,
)
from d2l_cli.config import Config, load_config
from d2l_cli.console_safety import harden_output_streams
from d2l_cli.content_search import (
    DEFAULT_SEARCH_LIMIT,
    MAX_SEARCH_LIMIT,
    SEARCH_KINDS,
    content_search_json,
    render_content_search_text,
    search_content,
)
from d2l_cli.content_service import ContentService
from d2l_cli.content_view import (
    DEFAULT_MAX_LINES,
    MAX_DEPTH_CEILING,
    MAX_LINES_CEILING,
    ModuleScopeError,
    find_module,
    render_tree_text,
    scope_line,
    scoped_tree,
)
from d2l_cli.course_guidance import NUMERIC_ID_HINT, course_error_message, course_limit_message
from d2l_cli.course_resolver import (
    CourseResolutionError,
    CourseResolver,
    validate_course_query,
)
from d2l_cli.course_service import CourseService
from d2l_cli.credentials import KeyringCredentialStore
from d2l_cli.diagnostics import (
    diagnostics_hints,
    diagnostics_report,
    extended_diagnostics_report,
)
from d2l_cli.discussion_service import DiscussionService
from d2l_cli.grade_service import GradeService
from d2l_cli.markdown_report import render_snapshot_markdown
from d2l_cli.models.announcement import Announcement
from d2l_cli.models.assignment import Assignment
from d2l_cli.models.assignment_completeness import (
    AssignmentCompleteness,
    AssignmentCompletenessStatus,
)
from d2l_cli.models.calendar import CalendarEvent, CalendarListing
from d2l_cli.models.content import ContentNode
from d2l_cli.models.course import Course
from d2l_cli.models.discussion import (
    DiscussionForum,
    DiscussionPost,
    DiscussionPosts,
    DiscussionTopic,
)
from d2l_cli.models.grade import GradeItem
from d2l_cli.models.quiz import AttemptListing, Quiz, QuizAttempt, QuizListing
from d2l_cli.models.syllabus import SyllabusCandidate, SyllabusDocument, SyllabusSearch
from d2l_cli.projected_evidence import EvidenceError as ProjectedEvidenceError
from d2l_cli.projected_evidence import load_evidence as load_projected_evidence
from d2l_cli.projected_queries import compare as compare_projected
from d2l_cli.projected_queries import lookup as lookup_projected
from d2l_cli.projected_queries import search as search_projected
from d2l_cli.projected_queries import situation as situation_projected
from d2l_cli.providers.brightspace_announcements import BrightspaceAnnouncementProvider
from d2l_cli.providers.brightspace_assignments import BrightspaceAssignmentProvider
from d2l_cli.providers.brightspace_calendar import BrightspaceCalendarProvider
from d2l_cli.providers.brightspace_content import BrightspaceContentProvider
from d2l_cli.providers.brightspace_courses import BrightspaceCourseProvider
from d2l_cli.providers.brightspace_discussions import BrightspaceDiscussionProvider
from d2l_cli.providers.brightspace_grades import BrightspaceGradeProvider
from d2l_cli.providers.brightspace_quizzes import BrightspaceQuizProvider
from d2l_cli.providers.valence_common import is_numeric_id
from d2l_cli.quiz_service import QuizService
from d2l_cli.report_export import ExportError, encode_report, publish_report, validate_destination
from d2l_cli.session_store import SessionStore
from d2l_cli.setup_guide import setup_text
from d2l_cli.snapshot_compare import (
    CompareInputError,
    compare_snapshots,
    load_snapshot_document,
    render_comparison_text,
    render_summary_text,
)
from d2l_cli.snapshot_history import (
    MAX_SNAPSHOTS,
    MIN_SNAPSHOTS,
    HistoryInputError,
    history_json,
    render_history,
)
from d2l_cli.snapshot_history_search import (
    DEFAULT_LIMIT as HSEARCH_DEFAULT_LIMIT,
)
from d2l_cli.snapshot_history_search import (
    MAX_LIMIT as HSEARCH_MAX_LIMIT,
)
from d2l_cli.snapshot_history_search import (
    history_search_json,
    render_history_search,
)
from d2l_cli.snapshot_inspect import (
    DEFAULT_LIMIT as INSPECT_DEFAULT_LIMIT,
)
from d2l_cli.snapshot_inspect import (
    MAX_LIMIT as INSPECT_MAX_LIMIT,
)
from d2l_cli.snapshot_inspect import (
    CourseSelectionError,
    inspect_json,
    render_inspection,
    render_inspection_summary,
)
from d2l_cli.snapshot_service import (
    SOURCES,
    CourseLimitExceededError,
    Snapshot,
    SnapshotService,
)
from d2l_cli.snapshot_timeline import (
    GRADE_UNSUPPORTED,
    TIMELINE_SOURCES,
    TimelineSelectionError,
    render_timeline,
    timeline_json,
)
from d2l_cli.student_briefing import (
    DEFAULT_ITEMS_PER_COURSE as BRIEFING_DEFAULT_ITEMS,
)
from d2l_cli.student_briefing import (
    MAX_ITEMS_PER_COURSE as BRIEFING_MAX_ITEMS,
)
from d2l_cli.student_briefing import (
    briefing_json,
    render_briefing,
)
from d2l_cli.student_entities import (
    DEFAULT_PAGE as ENTITY_DEFAULT_PAGE,
)
from d2l_cli.student_entities import (
    MAX_OFFSET as ENTITY_MAX_OFFSET,
)
from d2l_cli.student_entities import (
    MAX_PAGE as ENTITY_MAX_PAGE,
)
from d2l_cli.student_entities import lookup_json, render_entities
from d2l_cli.student_entities import search_json as entity_search_json
from d2l_cli.student_guide import guide_json, render_guide
from d2l_cli.student_review import (
    DEFAULT_ITEMS as REVIEW_DEFAULT_ITEMS,
)
from d2l_cli.student_review import (
    MAX_ITEMS as REVIEW_MAX_ITEMS,
)
from d2l_cli.student_review import (
    ReviewInputError,
    render_review,
    review_json,
)
from d2l_cli.student_situation import (
    DEFAULT_ITEMS as SITUATION_DEFAULT_ITEMS,
)
from d2l_cli.student_situation import (
    MAX_ITEMS as SITUATION_MAX_ITEMS,
)
from d2l_cli.student_situation import render_situation, situation_json
from d2l_cli.student_workflows import packet_json, render_packet, render_workflow, workflow_json
from d2l_cli.student_workspace import plan_json, render_plan, render_workspace, workspace_json
from d2l_cli.study_board import (
    BoardError,
    add_action,
    board_report,
    create_board,
    encode_board,
    load_board,
    reconcile,
    update_action,
)
from d2l_cli.study_board import (
    render_report as render_study_report,
)
from d2l_cli.study_revisions import (
    batch as batch_study_changes,
)
from d2l_cli.study_revisions import (
    compare as compare_study_boards,
)
from d2l_cli.study_revisions import (
    find as find_study_actions,
)
from d2l_cli.study_revisions import (
    history as study_history_report,
)
from d2l_cli.study_revisions import (
    json_report as study_json_report,
)
from d2l_cli.study_revisions import (
    load_changes,
)
from d2l_cli.study_revisions import (
    render as render_study_revision_report,
)
from d2l_cli.study_revisions import (
    restore as restore_study_board,
)
from d2l_cli.syllabus_notes import syllabus_find_notes
from d2l_cli.syllabus_service import SyllabusService
from d2l_cli.text_search import validate_search_text
from d2l_cli.validation_inventory import (
    build_manifest,
    inventory_document,
    preflight_report,
)

_ROOT_EPILOG = (
    "Getting started: d2l setup | d2l diagnostics | d2l auth login | d2l courses list\n\n"
    "Works offline (no login, no network): d2l setup | d2l diagnostics | d2l validate | "
    "d2l snapshot compare (also inspect, history, timeline, history-search) | "
    "d2l student review | d2l student packet | d2l student workflow | "
    "d2l agent skill generate. "
    "A live academic read uses your Brightspace account and needs a login. "
    "Commands with --course <id> need "
    "the numeric id: "
    "d2l courses resolve <course name or code>.\n\n"
    "Examples: d2l overview | d2l snapshot --format markdown | "
    "d2l assignments list --course <id> --json\n\n"
    "Exit codes: 0 success (a partial result also exits 0 with a stderr warning), "
    "1 error, 2 invalid usage. With --json, stdout carries only JSON; warnings and "
    "errors go to stderr. Counts are observed records, not verified provider totals; "
    "grades are never calculated."
)

_COURSE_ID_HELP = (
    "Numeric course (org-unit) id. Find it with: d2l courses resolve <course name or code>."
)

app = typer.Typer(
    name="d2l",
    help="Personal, GET-only CLI for your own Brightspace/D2L account.",
    epilog=_ROOT_EPILOG,
    no_args_is_help=True,
)


def _version_callback(value: bool) -> None:
    if value:
        from d2l_cli.app_version import installed_version

        typer.echo(f"d2l-cli {installed_version()}")
        raise typer.Exit(code=0)


@app.callback()
def _root(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the installed d2l-cli version and exit.",
    ),
) -> None:
    """Personal, GET-only CLI for your own Brightspace/D2L account."""


auth_app = typer.Typer(help="Manual browser login and live stored-session verification.")
app.add_typer(auth_app, name="auth")

courses_app = typer.Typer(help="Read courses from Brightspace (requires a session).")
app.add_typer(courses_app, name="courses")

assignments_app = typer.Typer(help="Read assignments from Brightspace (requires a session).")
app.add_typer(assignments_app, name="assignments")

grades_app = typer.Typer(help="Read visible grade items from Brightspace (requires a session).")
app.add_typer(grades_app, name="grades")

announcements_app = typer.Typer(help="Read announcements from Brightspace (requires a session).")
app.add_typer(announcements_app, name="announcements")

syllabus_app = typer.Typer(help="Find and fetch a course syllabus document (read-only).")
app.add_typer(syllabus_app, name="syllabus")
calendar_app = typer.Typer(help="Read your calendar events (read-only).")
app.add_typer(calendar_app, name="calendar")
quizzes_app = typer.Typer(help="Read quiz metadata and your own attempts (read-only).")
app.add_typer(quizzes_app, name="quizzes")
discussions_app = typer.Typer(help="Read discussion forums, topics and posts (read-only).")
app.add_typer(discussions_app, name="discussions")
content_app = typer.Typer(help="Read the course content hierarchy (no downloads).")
app.add_typer(content_app, name="content")
validate_app = typer.Typer(
    help="Offline provider-validation planning (no login, no network, no live validation)."
)
app.add_typer(validate_app, name="validate")
student_app = typer.Typer(
    help="Live overview/briefing; offline review, packet, workflow and workspace from saved files."
)
academic_app = typer.Typer(help="Read-only discovery across existing academic sources.")
app.add_typer(student_app, name="student")
app.add_typer(academic_app, name="academic")
evidence_app = typer.Typer(help="Offline queries over explicit projected academic evidence files.")
app.add_typer(evidence_app, name="evidence")
study_app = typer.Typer(help="Offline personal study boards and manual planning actions.")
app.add_typer(study_app, name="study")

snapshot_app = typer.Typer(
    help="Capture a live read-only snapshot by default; inspect and compare saved files offline.",
    invoke_without_command=True,
)
app.add_typer(snapshot_app, name="snapshot")

agent_app = typer.Typer(help="Explicit local agent integration files.")
agent_skill_app = typer.Typer(help="Portable agent instruction file.")
agent_app.add_typer(agent_skill_app, name="skill")
app.add_typer(agent_app, name="agent")

_ANNOUNCEMENT_PREVIEW_CHARS = 120


@app.command("diagnostics")
def diagnostics(
    json_output: bool = typer.Option(False, "--json", help="Emit local diagnostics as JSON."),
    extended: bool = typer.Option(
        False,
        "--extended",
        help="Emit schema version 2 with platform, config source and command groups.",
    ),
) -> None:
    """Inspect local capabilities without credentials or provider requests."""
    report = extended_diagnostics_report() if extended else diagnostics_report()
    if json_output:
        typer.echo(json.dumps(report))
        return
    typer.echo(f"D2L-CLI {report['application_version']} on Python {report['python_version']}")
    typer.echo(f"Configuration valid: {str(report['configuration_valid']).lower()}")
    if extended:
        typer.echo(f"Platform: {report['platform']['system']} {report['platform']['machine']}")
        typer.echo(f"Configuration source: {report['configuration_source']}")
        typer.echo(f"Command groups: {', '.join(report['command_groups'])}")
    typer.echo("Session presence: not checked; provider verification: not performed")
    missing = [name for name, available in report["dependencies"].items() if not available]
    if missing:
        typer.echo(f"Missing local dependencies: {', '.join(missing)}")
    typer.echo("")
    typer.echo("Next steps:")
    for hint in diagnostics_hints(report):
        typer.echo(f"  - {hint}")


@agent_skill_app.command("generate")
def agent_skill_generate(
    output: Path | None = typer.Option(  # noqa: B008 - Typer options use argument defaults
        None, "--output", help="New file directly in the current directory."
    ),
    preview: bool = typer.Option(False, "--preview", help="Print the template without writing."),
) -> None:
    """Generate portable agent guidance only when explicitly requested."""
    if preview:
        typer.echo(SKILL_TEXT, nl=False)
        return
    if output is None:
        typer.echo("error: --output is required unless --preview is used", err=True)
        raise typer.Exit(code=2)
    try:
        target = generate_skill(output, cwd=Path.cwd())
    except (ValueError, OSError):
        typer.echo("error: unsafe, existing, or unavailable output destination", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"Created {target.name}")


def _build_auth_service(config: Config) -> AuthService:
    session_store = SessionStore(KeyringCredentialStore(), origin=config.base_url)
    browser_auth = BrowserAuth()

    def verify_session(headers: Mapping[str, str]) -> None:
        client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
        try:
            BrightspaceCourseProvider(client).list_courses()
        finally:
            client.close()

    return AuthService(
        session_store=session_store,
        browser_auth=browser_auth,
        verify_session=verify_session,
    )


def _build_course_service(config: Config, headers: Mapping[str, str]) -> CourseService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return CourseService(BrightspaceCourseProvider(client))


def _build_assignment_service(config: Config, headers: Mapping[str, str]) -> AssignmentService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return AssignmentService(BrightspaceAssignmentProvider(client))


def _build_grade_service(config: Config, headers: Mapping[str, str]) -> GradeService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return GradeService(BrightspaceGradeProvider(client))


def _build_announcement_service(config: Config, headers: Mapping[str, str]) -> AnnouncementService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return AnnouncementService(BrightspaceAnnouncementProvider(client))


def _build_syllabus_service(config: Config, headers: Mapping[str, str]) -> SyllabusService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return SyllabusService(BrightspaceContentProvider(client))


def _build_content_service(config: Config, headers: Mapping[str, str]) -> ContentService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return ContentService(BrightspaceContentProvider(client))


def _build_calendar_service(config: Config, headers: Mapping[str, str]) -> CalendarService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return CalendarService(BrightspaceCalendarProvider(client))


def _build_quiz_service(config: Config, headers: Mapping[str, str]) -> QuizService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return QuizService(BrightspaceQuizProvider(client))


def _build_discussion_service(config: Config, headers: Mapping[str, str]) -> DiscussionService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return DiscussionService(BrightspaceDiscussionProvider(client))


def _build_assignment_overview_service(
    config: Config, headers: Mapping[str, str]
) -> AssignmentOverviewService:
    # Both services share one GET-only client/session. The overview adds no
    # endpoint: one existing course-list GET selects courses, then the existing
    # assignment-list GET is used once per selected course.
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return AssignmentOverviewService(
        CourseService(BrightspaceCourseProvider(client)),
        AssignmentService(BrightspaceAssignmentProvider(client)),
    )


def _build_academic_overview_service(
    config: Config, headers: Mapping[str, str]
) -> AcademicOverviewService:
    # One shared authenticated GET-only client serves one course-list read and
    # the established Assignment/Grades/Announcements reads once per selected
    # course.
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return AcademicOverviewService(
        CourseService(BrightspaceCourseProvider(client)),
        AssignmentService(BrightspaceAssignmentProvider(client)),
        GradeService(BrightspaceGradeProvider(client)),
        AnnouncementService(BrightspaceAnnouncementProvider(client)),
    )


def _build_snapshot_service(config: Config, headers: Mapping[str, str]) -> SnapshotService:
    client = D2LHttpClient(config.base_url, auth_header_provider=lambda: headers)
    return SnapshotService(
        CourseService(BrightspaceCourseProvider(client)),
        AssignmentService(BrightspaceAssignmentProvider(client)),
        GradeService(BrightspaceGradeProvider(client)),
        AnnouncementService(BrightspaceAnnouncementProvider(client)),
    )


def _snapshot_to_json(snapshot: Snapshot) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "generated_at": snapshot.generated_at,
        "requested_sources": list(snapshot.requested_sources),
        "successful_sources": list(snapshot.successful_sources),
        "partial": snapshot.partial,
        "service_calls": snapshot.service_calls,
        "http_request_count": None,
        "courses": [
            {
                "course": _course_to_json(entry.course),
                "sources": {
                    name: {
                        "status": state.status,
                        "completeness": state.completeness,
                        "error_code": state.error_code,
                        "observed_row_count": state.observed_row_count,
                        "page_size_ceiling": state.page_size_ceiling,
                    }
                    for name, state in entry.sources.items()
                },
                "assignments": [_assignment_to_json(a) for a in entry.assignments],
                "grade_items": [_grade_item_to_json(g) for g in entry.grade_items],
                "announcements": [_announcement_to_json(n) for n in entry.announcements],
            }
            for entry in snapshot.courses
        ],
    }


def _course_to_json(course: Course) -> dict[str, Any]:
    return {
        "id": course.id,
        "code": course.code,
        "name": course.name,
        "semester_name": course.semester_name,
        "is_active": course.is_active,
        "can_access": course.can_access,
        "is_new_enrollment": course.is_new_enrollment,
        "start_date": course.start_date,
        "end_date": course.end_date,
    }


def _assignment_to_json(assignment: Assignment) -> dict[str, Any]:
    # Only the normalized, supported fields -- no raw HTML, no provider
    # routes, no availability/feedback (see d2l_cli.models.assignment's
    # docstring for why those are omitted entirely rather than included as
    # null). due_date is an ISO-8601 string WITHOUT a UTC offset (the
    # provider displays no timezone; none is asserted), or null.
    return {
        "id": assignment.id,
        "course_id": assignment.course_id,
        "name": assignment.name,
        "submission_status": assignment.submission_status,
        "score": assignment.score,
        "due_date": assignment.due_date.isoformat() if assignment.due_date else None,
    }


def _grade_item_to_json(item: GradeItem) -> dict[str, Any]:
    # These are display strings, not numeric or academic interpretations.
    # Feedback content and parser metadata are intentionally absent.
    return {
        "course_id": item.course_id,
        "label": item.label,
        "displayed_points": item.displayed_points,
        "displayed_grade": item.displayed_grade,
        "displayed_weight": item.displayed_weight,
        "feedback_availability": item.feedback_availability.value,
    }


def _announcement_to_json(announcement: Announcement) -> dict[str, Any]:
    return {
        "course_id": announcement.course_id,
        "announcement_id": announcement.announcement_id,
        "title": announcement.title,
        "body": announcement.body,
        "detail_reference": announcement.detail_reference,
    }


def _terminal_text(value: str) -> str:
    """Render provider-controlled text without terminal control sequences.

    JSON output intentionally retains the established machine contract; this
    boundary is only for human-facing terminal output.
    """
    return sanitize_plain_text(value, preserve_lines=False)


def _announcement_title_for_terminal(announcement: Announcement) -> str:
    return _terminal_text(announcement.title)


def _announcement_body_for_terminal(announcement: Announcement) -> str | None:
    if announcement.body is None:
        return None
    return sanitize_plain_text(announcement.body) or None


def _announcement_preview(announcement: Announcement) -> str:
    body = _announcement_body_for_terminal(announcement)
    if body is None:
        return "(empty body)"
    one_line = sanitize_plain_text(body, preserve_lines=False)
    if len(one_line) <= _ANNOUNCEMENT_PREVIEW_CHARS:
        return one_line
    return one_line[: _ANNOUNCEMENT_PREVIEW_CHARS - 3].rstrip() + "..."


def _overview_item_to_json(item: AssignmentOverviewItem) -> dict[str, Any]:
    assignment = item.assignment
    return {
        "id": assignment.id,
        "course_id": assignment.course_id,
        "course_code": item.course.code,
        "course_name": item.course.name,
        "name": assignment.name,
        "due_date": assignment.due_date.isoformat() if assignment.due_date else None,
    }


def _completeness_to_json(completeness: AssignmentCompleteness) -> dict[str, Any]:
    return {
        "status": completeness.status.value,
        "observed_row_count": completeness.observed_row_count,
        "page_size_ceiling": completeness.page_size_ceiling,
    }


def _course_completeness_to_json(
    result: CourseAssignmentCompleteness,
) -> dict[str, Any]:
    return {
        "course_id": result.course.id,
        "course_code": result.course.code,
        **_completeness_to_json(result.completeness),
    }


def _academic_course_to_json(entry: AcademicCourseOverview) -> dict[str, Any]:
    return {
        "course": _course_to_json(entry.course),
        "retrieved_assignment_count": entry.retrieved_assignment_count,
        "recognized_due_date_count": entry.recognized_due_date_count,
        "without_recognized_due_date_count": entry.without_recognized_due_date_count,
        "visible_grade_item_count": entry.visible_grade_item_count,
        "assignment_completeness": _completeness_to_json(entry.assignment_completeness),
        "grade_completeness": entry.grade_completeness.value,
        "assignments": [_assignment_to_json(assignment) for assignment in entry.assignments],
        "grade_items": [_grade_item_to_json(item) for item in entry.grade_items],
        "retrieved_announcement_count": entry.retrieved_announcement_count,
        "announcement_completeness": entry.announcement_completeness.value,
        "announcements": [
            _announcement_to_json(announcement) for announcement in entry.announcements
        ],
    }


def _warn_if_uncertain(completeness: AssignmentCompleteness) -> None:
    if completeness.status == AssignmentCompletenessStatus.BELOW_PAGE_SIZE_BOUNDARY:
        return
    if completeness.status == AssignmentCompletenessStatus.POTENTIALLY_TRUNCATED:
        detail = (
            f"observed {completeness.observed_row_count} assignment-shaped rows, "
            f"reaching the selected page-size ceiling of {completeness.page_size_ceiling}"
        )
        typer.echo(
            f"warning: assignment results for this course may be truncated ({detail}); "
            "GET-only pagination is unavailable.",
            err=True,
        )
        return
    typer.echo(
        "warning: assignment result completeness for this course is unknown because the "
        "page-size boundary could not be assessed reliably.",
        err=True,
    )


def _warn_assignment_overview_completeness(result: AssignmentOverviewResult) -> None:
    potentially_truncated = sum(
        course_result.completeness.status == AssignmentCompletenessStatus.POTENTIALLY_TRUNCATED
        for course_result in result.course_completeness
    )
    unknown = sum(
        course_result.completeness.status == AssignmentCompletenessStatus.UNKNOWN
        for course_result in result.course_completeness
    )
    if potentially_truncated or unknown:
        typer.echo(
            "warning: assignment-list completeness is uncertain for "
            f"{potentially_truncated + unknown} course(s) "
            f"({potentially_truncated} reached the observed page-size boundary; "
            f"{unknown} could not be assessed).",
            err=True,
        )


def _warn_academic_overview_completeness(result: AcademicOverviewResult) -> None:
    potentially_truncated = sum(
        entry.assignment_completeness.status == AssignmentCompletenessStatus.POTENTIALLY_TRUNCATED
        for entry in result.courses
    )
    assignment_unknown = sum(
        entry.assignment_completeness.status == AssignmentCompletenessStatus.UNKNOWN
        for entry in result.courses
    )
    if potentially_truncated or assignment_unknown:
        typer.echo(
            "warning: assignment-list completeness is uncertain for "
            f"{potentially_truncated + assignment_unknown} course(s) "
            f"({potentially_truncated} reached the observed page-size boundary; "
            f"{assignment_unknown} could not be assessed).",
            err=True,
        )
    if result.courses:
        typer.echo(
            "warning: grade-list completeness cannot be verified for "
            f"{len(result.courses)} course(s); status is unknown.",
            err=True,
        )
        typer.echo(
            "warning: announcement-list completeness cannot be verified for "
            f"{len(result.courses)} course(s); status is unknown.",
            err=True,
        )


_OFFLINE_RECOVERY = {
    "file_unreadable": "Name an existing local file explicitly; nearby files are never searched.",
    "not_a_regular_file": "Use a regular file, not a directory or symbolic link.",
    "malformed_json": (
        "Use a valid UTF-8 JSON export or board; do not paste its contents into a bug report."
    ),
    "unsupported_encoding_utf16": (
        "In PowerShell, save with --output instead of redirecting with >."
    ),
    "unsupported_schema": "Use a supported v1 saved file with this version of the CLI.",
    "snapshots_not_chronological": "Pass a strictly earlier capture with --previous.",
    "invalid_date_range": (
        "Use valid YYYY-MM-DD bounds in ascending order: --due-from/--due-to "
        "for displayed academic dates or --target-from/--target-to for personal dates."
    ),
    "parent_hash_mismatch": (
        "Check the exact board revision files; do not edit an earlier revision in place."
    ),
    "revision_order": "Supply board revisions from older to newer.",
}


def _fail(*, json_output: bool, message: str, hint_code: str | None = None) -> NoReturn:
    # Errors always go to stderr, whether or not --json was requested, so
    # --json's stdout stays pure JSON (or empty) for a downstream consumer.
    typer.echo(f"error: {message}", err=True)
    if not json_output and hint_code in _OFFLINE_RECOVERY:
        typer.echo(f"hint: {_OFFLINE_RECOVERY[hint_code]}", err=True)
    raise typer.Exit(code=1)


def _load_cli_config() -> Config:
    try:
        return load_config()
    except D2LError as exc:
        _fail(json_output=False, message=str(exc))


@app.command("setup")
def setup(
    base_url: str | None = typer.Option(
        None, "--base-url", help="Validate this https origin and print how to configure it."
    ),
) -> None:
    """First-run guidance. Offline: no network, no files written, no credentials."""
    text, ok = setup_text(base_url)
    if not ok:
        typer.echo("error: base URL rejected", err=True)
        typer.echo(text, nl=False)
        raise typer.Exit(code=2)
    typer.echo(text, nl=False)


@auth_app.command("login")
def auth_login() -> None:
    """Launch an isolated browser to complete SSO/MFA and store the resulting session securely,
    bound to the configured site."""
    config = _load_cli_config()
    service = _build_auth_service(config)
    try:
        service.login(config.base_url)
    except SSOLoginFailedError as exc:
        _fail(json_output=False, message=f"login did not complete: {exc}")
    except D2LError as exc:
        _fail(json_output=False, message=str(exc))
    typer.echo("Login successful; session stored securely.")


@auth_app.command("status")
def auth_status() -> None:
    """Report whether an authenticated session is available."""
    config = _load_cli_config()
    service = _build_auth_service(config)
    result = service.status()
    typer.echo(f"{result.state.value}: {result.detail}")
    if result.state != AuthState.AUTHENTICATED:
        raise typer.Exit(code=1)


@courses_app.command("list")
def courses_list(
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
    show_ids: bool = typer.Option(
        False,
        "--ids",
        help="Text only: add each course's numeric id as a first column. JSON always has ids.",
    ),
) -> None:
    """List your enrolled courses (text: code, name, semester; --ids adds the numeric id)."""
    config = _load_cli_config()
    auth = _build_auth_service(config)

    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    try:
        courses = _build_course_service(config, headers).list_courses()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    if json_output:
        typer.echo(json.dumps({"courses": [_course_to_json(c) for c in courses]}))
        return

    if not courses:
        typer.echo("No courses found.")
        return
    for course in courses:
        columns = [
            _terminal_text(course.code),
            _terminal_text(course.name),
            _terminal_text(course.semester_name),
        ]
        if show_ids:
            columns.insert(0, _terminal_text(course.id))
        typer.echo("\t".join(columns))


@assignments_app.command("list")
def assignments_list(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
    include_completeness: bool = typer.Option(
        False,
        "--include-completeness",
        help="With --json, add source-page completeness metadata.",
    ),
) -> None:
    """List assignments for a course.

    The due date, when the list page shows one, is the provider-displayed
    date/time with NO timezone asserted. Unsupported fields (availability,
    feedback, action routes) are intentionally absent -- see docs/PROVIDER_NOTES.md,
    "Phase 2A" / "Phase 3A" / "Phase 3B". Requires an explicit course id;
    this command does not search or fuzzy-match by course name/title.

    Text output is tab-separated: name, status, score, due (``-`` when
    absent); the due column is last so earlier columns keep their positions.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)

    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    try:
        page = _build_assignment_service(config, headers).get_assignment_list(course_id)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    _warn_if_uncertain(page.completeness)
    assignments = page.assignments

    if json_output:
        payload: dict[str, Any] = {"assignments": [_assignment_to_json(a) for a in assignments]}
        if include_completeness:
            payload["completeness"] = _completeness_to_json(page.completeness)
        typer.echo(json.dumps(payload))
        return

    if not assignments:
        typer.echo("No assignments found.")
        return
    for assignment in assignments:
        status = _terminal_text(assignment.submission_status or "-")
        score = _terminal_text(assignment.score or "-")
        due = assignment.due_date.isoformat() if assignment.due_date else "-"
        typer.echo(f"{_terminal_text(assignment.name)}\t{status}\t{score}\t{due}")


@assignments_app.command("overview")
def assignments_overview(
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
    chronological: bool = typer.Option(
        False,
        "--chronological",
        help="Sort recognized due dates earliest first; assignments without due dates come last.",
    ),
    all_courses: bool = typer.Option(
        False,
        "--all-courses",
        help="Include inactive accessible courses; the default is active accessible courses only.",
    ),
    include_completeness: bool = typer.Option(
        False,
        "--include-completeness",
        help="With --json, add per-course source-page completeness metadata.",
    ),
) -> None:
    """List assignments across courses using existing GET-only providers.

    Text output is tab-separated: course code, course name, assignment name,
    due date (``-`` when absent). Due dates remain timezone-naive provider
    display values. No overdue/due-soon/completion state is inferred.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)

    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    try:
        result: AssignmentOverviewResult = _build_assignment_overview_service(
            config, headers
        ).get_overview(
            active_only=not all_courses,
            chronological=chronological,
        )
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    _warn_assignment_overview_completeness(result)
    items = result.items

    if json_output:
        payload = {"assignments": [_overview_item_to_json(item) for item in items]}
        if include_completeness:
            payload["course_completeness"] = [
                _course_completeness_to_json(course_result)
                for course_result in result.course_completeness
            ]
        typer.echo(json.dumps(payload))
        return

    if not items:
        scope = "accessible courses" if all_courses else "active accessible courses"
        typer.echo(f"No assignments found across {scope}.")
        return
    for item in items:
        due = item.assignment.due_date.isoformat() if item.assignment.due_date else "-"
        typer.echo(
            f"{_terminal_text(item.course.code)}\t"
            f"{_terminal_text(item.course.name)}\t"
            f"{_terminal_text(item.assignment.name)}\t{due}"
        )


def _preflight_output(output: Path | None, report_format: str) -> Path | None:
    """Validate an explicit --output before credentials or the network are touched."""
    if output is None:
        return None
    try:
        return validate_destination(output, cwd=Path.cwd(), report_format=report_format)
    except ExportError as exc:
        _usage_error(f"--output rejected ({exc.code})")


def _emit_report(body: str, *, destination: Path | None) -> None:
    """Print the report, or publish it exclusively to the validated destination."""
    if destination is None:
        typer.echo(body, nl=False)
        return
    try:
        data = encode_report(body)
        publish_report(destination, data)
    except ExportError as exc:
        _fail(json_output=False, message=f"report was not written ({exc.code})")
    typer.echo(f"Wrote {len(data)} bytes to {_terminal_text(destination.name)}", err=True)
    typer.echo(
        "note: this file contains academic records; store and share it accordingly. "
        "On Windows its permissions are inherited from the folder.",
        err=True,
    )


@snapshot_app.callback(invoke_without_command=True)
def academic_snapshot(
    ctx: typer.Context,
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON snapshot."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    source: str = typer.Option(
        ",".join(SOURCES),
        "--sources",
        help="Comma-separated sources: assignments,grades,announcements.",
    ),
    max_courses: int = typer.Option(10, "--max-courses", help="Maximum selected courses (1-20)."),
    all_courses: bool = typer.Option(False, "--all-courses"),
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            help="Write the report to a NEW local file (never overwrites; .json/.md/.txt).",
        ),
    ] = None,
) -> None:
    """Read a bounded academic snapshot from existing course-scoped services."""
    if ctx.invoked_subcommand is not None:
        return
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        typer.echo(
            "error: --format accepts text or markdown and cannot be combined with --json",
            err=True,
        )
        raise typer.Exit(code=2)
    selected = tuple(part.strip() for part in source.split(","))
    if (
        not selected
        or len(set(selected)) != len(selected)
        or any(s not in SOURCES for s in selected)
    ):
        typer.echo("error: --sources requires unique supported sources", err=True)
        raise typer.Exit(code=2)
    if not 1 <= max_courses <= 20:
        typer.echo("error: --max-courses must be between 1 and 20", err=True)
        raise typer.Exit(code=2)
    destination = _preflight_output(output, "json" if json_output else output_format)
    config = _load_cli_config()
    try:
        headers = _build_auth_service(config).header_provider()
        result = _build_snapshot_service(config, headers).get_snapshot(
            sources=selected, active_only=not all_courses, max_courses=max_courses
        )
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    except CourseLimitExceededError as exc:
        _fail(json_output=json_output, message=course_limit_message(exc.selected, exc.limit))
    except ValueError:
        _fail(json_output=json_output, message="snapshot scope or normalized data is invalid")

    successes = sum(
        entry.sources[name].status == "success"
        for entry in result.courses
        for name in result.requested_sources
    )
    total_failure = result.partial and successes == 0
    if json_output:
        body = json.dumps(_snapshot_to_json(result)) + "\n"
    elif output_format == "markdown":
        body = render_snapshot_markdown(result)
    else:
        lines = [
            f"Snapshot: {len(result.courses)} course(s), "
            f"{successes} successful source read(s), partial={str(result.partial).lower()}"
        ]
        for entry in result.courses:
            lines.append(f"  {_terminal_text(entry.course.code)}:")
            for name, count in (
                ("assignments", len(entry.assignments)),
                ("grades", len(entry.grade_items)),
                ("announcements", len(entry.announcements)),
            ):
                state = entry.sources[name]
                detail = f"{count} returned" if state.status == "success" else state.status
                lines.append(f"    {name}: {detail}")
        body = "\n".join(lines) + "\n"
    if destination is not None and total_failure:
        _fail(json_output=json_output, message="no report written: every requested read failed")
    _emit_report(body, destination=destination)
    if result.partial:
        typer.echo("warning: snapshot contains failed sources; inspect source statuses", err=True)
    if total_failure:
        raise typer.Exit(code=1)


@snapshot_app.command("compare")
def snapshot_compare_command(
    old: Annotated[Path, typer.Argument(help="Earlier `snapshot --json` export.")],
    new: Annotated[Path, typer.Argument(help="Later `snapshot --json` export.")],
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned comparison JSON."),
    summary: bool = typer.Option(
        False, "--summary", help="Text only: print a concise digest instead of every change."
    ),
) -> None:
    """Compare two saved snapshot JSON files offline (no login, no network, no writes)."""
    if summary and json_output:
        _usage_error("--summary is a text digest and cannot be combined with --json")
    try:
        old_doc = load_snapshot_document(old)
        new_doc = load_snapshot_document(new)
        result = compare_snapshots(old_doc, new_doc)
    except CompareInputError as exc:
        # Fixed codes only: never the path, file contents, or a parser message.
        _fail(json_output=json_output, message=f"cannot compare: {exc.code}")
    if json_output:
        typer.echo(json.dumps(result))
    elif summary:
        typer.echo(render_summary_text(result), nl=False)
    else:
        typer.echo(render_comparison_text(result), nl=False)


@snapshot_app.command("inspect")
def snapshot_inspect_command(
    path: Annotated[Path, typer.Argument(help="A saved `snapshot --json` export.")],
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned inspection JSON."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Course id, code or name as saved (repeatable, exact)."),
    ] = None,
    source: Annotated[
        list[str] | None,
        typer.Option("--source", help="assignments, grades or announcements (repeatable)."),
    ] = None,
    search: Annotated[str | None, typer.Option("--search", help=_SEARCH_HELP)] = None,
    limit: int = typer.Option(
        INSPECT_DEFAULT_LIMIT, "--limit", help=f"Maximum records shown (1-{INSPECT_MAX_LIMIT})."
    ),
    show_body_previews: bool = typer.Option(
        False,
        "--show-body-previews",
        help="Also show a bounded, sanitized preview of matching announcement bodies.",
    ),
    summary: bool = typer.Option(
        False, "--summary", help="Text/Markdown only: a concise digest instead of records."
    ),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Explore one saved snapshot offline (no login, no network, no credentials, no writes)."""
    chosen = tuple(source or ())
    if len(set(chosen)) != len(chosen) or any(x not in SOURCES for x in chosen):
        _usage_error("--source must be assignments, grades or announcements (each at most once)")
    if not 1 <= limit <= INSPECT_MAX_LIMIT:
        _usage_error(f"--limit must be between 1 and {INSPECT_MAX_LIMIT}")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    if summary and json_output:
        _usage_error("--summary is a text digest and cannot be combined with --json")
    folded: str | None = None
    if search is not None:
        try:
            folded = validate_search_text(search)
        except ValueError:
            _usage_error("--search must be 1-100 printable characters")
    if len(course or []) > 20 or any(not c.strip() or len(c) > 200 for c in (course or [])):
        _usage_error("--course values must be 1-200 characters (at most 20)")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        document = load_snapshot_document(path)
        payload = inspect_json(
            document,
            courses=tuple(course or ()),
            sources=tuple(x for x in SOURCES if x in chosen) or SOURCES,
            search=folded,
            limit=limit,
            show_body_previews=show_body_previews,
        )
    except CompareInputError as exc:
        # Fixed codes only: never the path, file contents, or a parser message.
        _fail(json_output=json_output, message=f"cannot inspect: {exc.code}", hint_code=exc.code)
    except CourseSelectionError as exc:
        _fail(json_output=json_output, message=str(exc))
    if json_output:
        _emit_report(json.dumps(payload) + "\n", destination=destination)
    else:
        render = render_inspection_summary if summary else render_inspection
        _emit_report(render(payload, markdown=output_format == "markdown"), destination=destination)


@snapshot_app.command("history")
def snapshot_history_command(
    paths: Annotated[
        list[Path],
        typer.Argument(
            metavar="SNAPSHOT.json...",
            help=f"{MIN_SNAPSHOTS}-{MAX_SNAPSHOTS} saved `snapshot --json` exports.",
        ),
    ],
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned history JSON."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Numeric course id to keep (repeatable, at most 20)."),
    ] = None,
    source: Annotated[
        list[str] | None,
        typer.Option("--source", help="assignments, grades or announcements (repeatable)."),
    ] = None,
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Summarize observed changes across saved snapshots, offline (no login, network or writes).

    Snapshots are ordered by their own generated_at time and only consecutive pairs are compared.
    Same-origin continuity is not verified: snapshot files carry no provider origin.
    """
    if not MIN_SNAPSHOTS <= len(paths) <= MAX_SNAPSHOTS:
        _usage_error(f"give between {MIN_SNAPSHOTS} and {MAX_SNAPSHOTS} snapshot files")
    chosen = tuple(source or ())
    if len(set(chosen)) != len(chosen) or any(x not in SOURCES for x in chosen):
        _usage_error("--source must be assignments, grades or announcements (each at most once)")
    ids = tuple(course or ())
    if len(ids) > 20 or len(set(ids)) != len(ids) or any(not is_numeric_id(c) for c in ids):
        _usage_error("--course must be a numeric course id (each at most once, at most 20)")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        payload = history_json(
            list(paths), courses=ids, sources=tuple(x for x in SOURCES if x in chosen) or SOURCES
        )
    except HistoryInputError as exc:
        # Fixed codes and a 1-based input position only: never a path, content or parser text.
        where = f" (input {exc.position})" if exc.position else ""
        _fail(json_output=json_output, message=f"cannot build history: {exc.code}{where}")
    except CompareInputError as exc:
        _fail(json_output=json_output, message=f"cannot build history: {exc.code}")
    if json_output:
        _emit_report(json.dumps(payload) + "\n", destination=destination)
    else:
        _emit_report(
            render_history(payload, markdown=output_format == "markdown"), destination=destination
        )


@snapshot_app.command("timeline")
def snapshot_timeline_command(
    paths: Annotated[
        list[Path],
        typer.Argument(
            metavar="SNAPSHOT.json...",
            help=f"{MIN_SNAPSHOTS}-{MAX_SNAPSHOTS} saved `snapshot --json` exports.",
        ),
    ],
    course: str = typer.Option(..., "--course", help="Exact numeric course id."),
    source: str = typer.Option(..., "--source", help="assignments or announcements."),
    record_id: str = typer.Option(..., "--id", help="Exact provider record id (numeric)."),
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned timeline JSON."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Trace ONE assignment or announcement across saved snapshots, offline.

    Find the ids with `snapshot inspect FILE --course ID --source assignments`. Identity is the
    course id plus the provider record id; grade items cannot be traced. Same-origin continuity
    is not verified: snapshot files carry no provider origin.
    """
    if not MIN_SNAPSHOTS <= len(paths) <= MAX_SNAPSHOTS:
        _usage_error(f"give between {MIN_SNAPSHOTS} and {MAX_SNAPSHOTS} snapshot files")
    if source == "grades":
        _usage_error(GRADE_UNSUPPORTED)
    if source not in TIMELINE_SOURCES:
        _usage_error("--source must be assignments or announcements")
    if not is_numeric_id(course):
        _usage_error("--course must be a numeric course id")
    if not is_numeric_id(record_id):
        _usage_error("--id must be a numeric provider record id")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        payload = timeline_json(list(paths), course_id=course, source=source, record_id=record_id)
    except HistoryInputError as exc:
        where = f" (input {exc.position})" if exc.position else ""
        _fail(json_output=json_output, message=f"cannot build timeline: {exc.code}{where}")
    except CompareInputError as exc:
        _fail(json_output=json_output, message=f"cannot build timeline: {exc.code}")
    except TimelineSelectionError as exc:
        _usage_error(str(exc))
    if json_output:
        _emit_report(json.dumps(payload) + "\n", destination=destination)
    else:
        _emit_report(
            render_timeline(payload, markdown=output_format == "markdown"), destination=destination
        )


@snapshot_app.command("history-search")
def snapshot_history_search_command(
    paths: Annotated[
        list[Path],
        typer.Argument(
            metavar="SNAPSHOT.json...",
            help=f"{MIN_SNAPSHOTS}-{MAX_SNAPSHOTS} saved `snapshot --json` exports.",
        ),
    ],
    query: str = typer.Option(
        ..., "--query", help="Case-insensitive text to find (local, 1-100 printable characters)."
    ),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Numeric course id to keep (repeatable, at most 20)."),
    ] = None,
    source: Annotated[
        list[str] | None,
        typer.Option("--source", help="assignments, grades or announcements (repeatable)."),
    ] = None,
    limit: int = typer.Option(
        HSEARCH_DEFAULT_LIMIT, "--limit", help=f"Maximum results (1-{HSEARCH_MAX_LIMIT})."
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned search JSON."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Search several saved snapshots offline (no login, network or writes).

    Assignments and announcements are grouped by provider id (renames keep their identity); grade
    items have no identity and are listed individually. Same-origin continuity is not verified.
    """
    if not MIN_SNAPSHOTS <= len(paths) <= MAX_SNAPSHOTS:
        _usage_error(f"give between {MIN_SNAPSHOTS} and {MAX_SNAPSHOTS} snapshot files")
    try:
        folded = validate_search_text(query)
    except ValueError:
        _usage_error("--query must be 1-100 printable characters")
    chosen = tuple(source or ())
    if len(set(chosen)) != len(chosen) or any(x not in SOURCES for x in chosen):
        _usage_error("--source must be assignments, grades or announcements (each at most once)")
    ids = tuple(course or ())
    if len(ids) > 20 or len(set(ids)) != len(ids) or any(not is_numeric_id(c) for c in ids):
        _usage_error("--course must be a numeric course id (each at most once, at most 20)")
    if not 1 <= limit <= HSEARCH_MAX_LIMIT:
        _usage_error(f"--limit must be between 1 and {HSEARCH_MAX_LIMIT}")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        payload = history_search_json(
            list(paths),
            query=folded,
            courses=ids,
            sources=tuple(x for x in SOURCES if x in chosen) or SOURCES,
            limit=limit,
        )
    except HistoryInputError as exc:
        where = f" (input {exc.position})" if exc.position else ""
        _fail(json_output=json_output, message=f"cannot search history: {exc.code}{where}")
    except CompareInputError as exc:
        _fail(json_output=json_output, message=f"cannot search history: {exc.code}")
    if json_output:
        _emit_report(json.dumps(payload) + "\n", destination=destination)
    else:
        _emit_report(
            render_history_search(payload, markdown=output_format == "markdown"),
            destination=destination,
        )


@validate_app.command("inventory")
def validate_inventory(
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned inventory JSON."),
    manifest: bool = typer.Option(
        False, "--manifest", help="Emit the default validation manifest instead."
    ),
) -> None:
    """Print the offline validation inventory (what a later, authorized check would need)."""
    document = build_manifest() if manifest else inventory_document()
    if json_output or manifest:
        typer.echo(json.dumps(document))
        return
    typer.echo("Validation inventory (offline; no provider verification performed)")
    for entry in document["entries"]:
        budget = entry["request_budget"]
        typer.echo(
            f"- {entry['feature']}: {entry['evidence_class']}; reads {budget['provider_reads']}"
            f" + discovery {budget['version_discovery_requests']}; "
            f"side-effect risk {entry['side_effect_risk']}; "
            f"ordinary batch {'yes' if entry['ordinary_batch_eligible'] else 'NO'}"
        )


@validate_app.command("preflight")
def validate_preflight(
    manifest: Annotated[
        Path | None, typer.Option("--manifest", help="Optional explicit manifest file to check.")
    ] = None,
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned preflight JSON."),
) -> None:
    """Offline preflight: no login, no network, no config, no compatibility verdict."""
    report = preflight_report(manifest)
    if json_output:
        typer.echo(json.dumps(report))
    else:
        typer.echo("Validation preflight (offline)")
        typer.echo(f"  provider compatibility: {report['provider_compatibility']}")
        typer.echo(f"  live validation authorized: {report['live_validation_authorized']}")
        typer.echo(f"  manifest: {report['manifest']['status']}")
    if report["manifest"]["status"] == "invalid":
        typer.echo(f"error: manifest rejected ({report['manifest']['error_code']})", err=True)
        raise typer.Exit(code=1)


@validate_app.command("report")
def validate_report(
    evidence: Annotated[Path, typer.Argument(help="Explicit compatibility-evidence JSON file.")],
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned report JSON."),
) -> None:
    """Summarize recorded, redacted compatibility evidence offline (writes nothing)."""
    try:
        report = compatibility_report(load_evidence(evidence))
    except EvidenceError as exc:
        _fail(json_output=json_output, message=f"cannot read evidence: {exc.code}")
    typer.echo(json.dumps(report) if json_output else render_report_text(report), nl=json_output)


@app.command("overview")
def academic_overview(
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
    all_courses: bool = typer.Option(
        False,
        "--all-courses",
        help="Include inactive accessible courses; the default is active accessible courses only.",
    ),
    details: bool = typer.Option(
        False,
        "--details",
        help="In text mode, show all assignments, grades, and announcement bodies.",
    ),
) -> None:
    """Summarize courses, assignments, visible grades, and announcements.

    Counts describe records returned by the existing providers, not complete
    Brightspace totals. Due dates retain their timezone-naive display meaning;
    no deadline status, grade performance, or announcement recency is inferred.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)

    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    try:
        result = _build_academic_overview_service(config, headers).get_overview(
            active_only=not all_courses
        )
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    _warn_academic_overview_completeness(result)

    if json_output:
        typer.echo(
            json.dumps({"courses": [_academic_course_to_json(entry) for entry in result.courses]})
        )
        return

    if not result.courses:
        scope = "accessible courses" if all_courses else "active accessible courses"
        typer.echo(f"No {scope} found.")
        return

    preview_limit = 3
    details_available = False
    for position, entry in enumerate(result.courses):
        if position:
            typer.echo("")
        typer.echo(
            f"Course: {_terminal_text(entry.course.code)} - {_terminal_text(entry.course.name)}"
        )
        typer.echo(f"  Retrieved assignments: {entry.retrieved_assignment_count}")
        typer.echo(f"  Recognized due dates: {entry.recognized_due_date_count}")
        typer.echo(f"  Without recognized due dates: {entry.without_recognized_due_date_count}")
        typer.echo(f"  Visible grade items: {entry.visible_grade_item_count}")
        typer.echo(f"  Retrieved announcements: {entry.retrieved_announcement_count}")

        shown_assignments = entry.assignments if details else entry.assignments[:preview_limit]
        if shown_assignments:
            typer.echo(
                "  Assignments "
                f"(showing {len(shown_assignments)} of {entry.retrieved_assignment_count}):"
            )
            for assignment in shown_assignments:
                due = assignment.due_date.isoformat() if assignment.due_date else "-"
                typer.echo(f"    {_terminal_text(assignment.name)}\t{due}")
        else:
            typer.echo("  Assignments: none retrieved.")

        shown_announcements = (
            entry.announcements if details else entry.announcements[:preview_limit]
        )
        if shown_announcements:
            typer.echo(
                "  Announcements "
                f"(showing {len(shown_announcements)} of "
                f"{entry.retrieved_announcement_count}):"
            )
            for announcement_position, announcement in enumerate(shown_announcements, start=1):
                typer.echo(
                    f"    {announcement_position}. {_announcement_title_for_terminal(announcement)}"
                )
                if details:
                    body = _announcement_body_for_terminal(announcement)
                    if body is None:
                        typer.echo("       (empty body)")
                    else:
                        for line in body.split("\n"):
                            typer.echo(f"       {line}" if line else "")
        else:
            typer.echo("  Announcements: none retrieved.")

        if details:
            if entry.grade_items:
                typer.echo("  Grade items (displayed values):")
                typer.echo("    Grade item\tPoints\tGrade\tWeight\tFeedback")
                for item in entry.grade_items:
                    points = _terminal_text(
                        item.displayed_points if item.displayed_points is not None else "-"
                    )
                    grade = _terminal_text(
                        item.displayed_grade if item.displayed_grade is not None else "-"
                    )
                    weight = _terminal_text(
                        item.displayed_weight if item.displayed_weight is not None else "-"
                    )
                    typer.echo(
                        f"    {_terminal_text(item.label)}\t{points}\t{grade}\t{weight}\t"
                        f"{item.feedback_availability.value}"
                    )
            else:
                typer.echo("  Grade items: none visible.")
        elif (
            entry.retrieved_assignment_count > len(shown_assignments)
            or entry.visible_grade_item_count > 0
            or entry.retrieved_announcement_count > 0
        ):
            details_available = True

    if details_available:
        typer.echo("")
        typer.echo(
            "Use --details to show all retrieved assignments, visible grade-item "
            "details, and announcement bodies."
        )


@grades_app.command("list")
def grades_list(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
    include_completeness: bool = typer.Option(
        False,
        "--include-completeness",
        help="With --json, add the evidence-bounded list completeness status.",
    ),
) -> None:
    """List visible grade items for one explicitly selected course.

    Points, grade, and weight are the strings Brightspace displays. They are
    never parsed, calculated, or assigned academic states. A ``-`` in text
    output means the corresponding displayed value is absent; JSON uses null.
    Feedback reports availability only and never includes feedback content.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)

    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    try:
        page = _build_grade_service(config, headers).get_grade_list(course_id)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    items = page.items
    if any(item.course_id != course_id for item in items):
        _fail(
            json_output=json_output,
            message="grade results did not match the requested course",
        )

    if json_output:
        payload: dict[str, Any] = {"grade_items": [_grade_item_to_json(item) for item in items]}
        if include_completeness:
            payload["completeness"] = page.completeness.value
        typer.echo(json.dumps(payload))
        return

    typer.echo(
        "warning: grade-list completeness cannot be verified; status is unknown.",
        err=True,
    )

    if not items:
        typer.echo("No visible grade items found.")
        return

    typer.echo("Grade item\tPoints\tGrade\tWeight\tFeedback")
    for item in items:
        points = _terminal_text(item.displayed_points if item.displayed_points is not None else "-")
        grade = _terminal_text(item.displayed_grade if item.displayed_grade is not None else "-")
        weight = _terminal_text(item.displayed_weight if item.displayed_weight is not None else "-")
        typer.echo(
            f"{_terminal_text(item.label)}\t{points}\t{grade}\t{weight}\t"
            f"{item.feedback_availability.value}"
        )


@announcements_app.command("list")
def announcements_list(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
    details: bool = typer.Option(
        False,
        "--details",
        help="In text mode, show each complete sanitized body.",
    ),
    include_completeness: bool = typer.Option(
        False,
        "--include-completeness",
        help="With --json, add the evidence-bounded list completeness status.",
    ),
) -> None:
    """List sanitized announcements for one explicitly selected course.

    The default text view shows each title and a short one-line body preview.
    ``--details`` shows the complete sanitized plain-text body. JSON has the
    stable shape ``{"announcements": [...]}``; each record contains only
    ``course_id``, ``announcement_id``, ``title``, ``body``, and
    ``detail_reference``. No detail pages or embedded resources are loaded.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)

    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    try:
        page = _build_announcement_service(config, headers).get_announcement_list(course_id)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    announcements = page.items
    if any(announcement.course_id != course_id for announcement in announcements):
        _fail(
            json_output=json_output,
            message="announcement results did not match the requested course",
        )

    if json_output:
        payload: dict[str, Any] = {
            "announcements": [_announcement_to_json(announcement) for announcement in announcements]
        }
        if include_completeness:
            payload["completeness"] = page.completeness.value
        typer.echo(json.dumps(payload))
        return

    typer.echo(
        "warning: announcement-list completeness cannot be verified; status is unknown.",
        err=True,
    )

    if not announcements:
        typer.echo("No announcements found.")
        return

    for position, announcement in enumerate(announcements, start=1):
        if details and position > 1:
            typer.echo("")
        typer.echo(f"{position}. {_announcement_title_for_terminal(announcement)}")
        if details:
            body = _announcement_body_for_terminal(announcement)
            if body is None:
                typer.echo("   (empty body)")
                continue
            for line in body.split("\n"):
                typer.echo(f"   {line}" if line else "")
            continue
        typer.echo(f"   {_announcement_preview(announcement)}")


def _syllabus_candidate_to_json(candidate: SyllabusCandidate) -> dict[str, Any]:
    topic = candidate.topic
    return {
        "topic_id": topic.topic_id,
        "title": topic.title,
        "module_path": list(topic.module_path),
        "kind": topic.kind.value,
        "file_extension": topic.file_extension,
        "last_modified": topic.last_modified,
        "score": candidate.score,
        "reasons": list(candidate.reasons),
        "fetchable": candidate.fetchable,
    }


def _syllabus_search_to_json(search: SyllabusSearch) -> dict[str, Any]:
    return {
        "syllabus_search": {
            "course_id": search.course_id,
            "api_version": search.api_version,
            "topic_count": search.topic_count,
            "recommended_topic_id": search.recommended_topic_id,
            "candidates": [_syllabus_candidate_to_json(c) for c in search.candidates],
        }
    }


def _syllabus_document_to_json(document: SyllabusDocument) -> dict[str, Any]:
    return {
        "syllabus_document": {
            "course_id": document.course_id,
            "topic_id": document.topic_id,
            "title": document.title,
            "module_path": list(document.module_path),
            "file_name": document.file_name,
            "media_type": document.media_type,
            "size_bytes": len(document.content),
            "sha256": document.sha256,
            "api_version": document.api_version,
            "content_base64": base64.b64encode(document.content).decode("ascii"),
        }
    }


@syllabus_app.command("find")
def syllabus_find(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
) -> None:
    """Rank the course's visible content topics that may be its syllabus.

    Reads the course table of contents once. JSON has the stable shape
    ``{"syllabus_search": {...}}``; ``recommended_topic_id`` is set only when exactly one
    downloadable candidate clearly leads, otherwise it is null and the caller chooses.
    """
    _require_numeric_id(course_id, "--course")
    config = _load_cli_config()
    auth = _build_auth_service(config)
    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        search = _build_syllabus_service(config, headers).find(course_id)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    if json_output:
        typer.echo(json.dumps(_syllabus_search_to_json(search)))
        return
    if not search.candidates:
        typer.echo("No syllabus candidates found in this course's contents.")
    for candidate in search.candidates:
        marker = "*" if candidate.topic.topic_id == search.recommended_topic_id else " "
        typer.echo(
            f"{marker} {candidate.topic.topic_id}	{_terminal_text(candidate.topic.title)}"
            f"	{candidate.score}	{','.join(candidate.reasons)}"
        )
    for note in syllabus_find_notes(search):
        typer.echo(f"note: {note}", err=True)


@syllabus_app.command("fetch")
def syllabus_fetch(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    topic_id: str = typer.Option(
        ..., "--topic", help="Topic id from 'd2l syllabus find' (must be a listed file)."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit the document as JSON (required: content is base64)."
    ),
) -> None:
    """Download one listed course file (PDF, Word .docx or plain text, at most 8 MiB).

    Only a topic that the course's own contents list as a visible downloadable file is fetched.
    The document is returned as base64 inside the JSON object; nothing is written to disk.
    """
    if not json_output:
        typer.echo("error: 'syllabus fetch' requires --json", err=True)
        raise typer.Exit(code=2)
    _require_numeric_id(course_id, "--course")
    _require_numeric_id(topic_id, "--topic")
    config = _load_cli_config()
    auth = _build_auth_service(config)
    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        document = _build_syllabus_service(config, headers).fetch(course_id, topic_id)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    typer.echo(json.dumps(_syllabus_document_to_json(document)))


def _calendar_instant(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _event_to_json(event: CalendarEvent) -> dict[str, Any]:
    entity = event.associated_entity
    return {
        "event_id": event.event_id,
        "course_id": event.course_id,
        "course_name": event.course_name,
        "course_code": event.course_code,
        "title": event.title,
        "description": event.description,
        "all_day": event.all_day,
        "start_utc": event.start_utc,
        "end_utc": event.end_utc,
        "start_day": event.start_day,
        "end_day": event.end_day,
        "recurring": event.recurring,
        "occurrence_id": event.occurrence_id,
        "occurrences_expanded": event.occurrences_expanded,
        "event_type": event.event_type,
        "associated_entity": (
            None if entity is None else {"type": entity.entity_type, "id": entity.entity_id}
        ),
        "view_reference": event.view_reference,
    }


def _calendar_listing_to_json(listing: CalendarListing, *, course_id: str | None) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if course_id is not None:
        body["course_id"] = course_id
    body.update(
        {
            "window": {
                "start": _calendar_instant(listing.window.start),
                "end": _calendar_instant(listing.window.end),
            },
            "complete": listing.complete,
            "incomplete_reasons": list(listing.incomplete_reasons),
            "recurrence": {
                "mode": listing.recurrence_mode,
                "unexpanded_recurring_events": listing.unexpanded_recurring,
                "occurrence_route_fallback_courses": list(listing.occurrence_fallback_courses),
            },
            "courses_requested": listing.courses_requested,
            "courses_failed": [
                {"course_id": failure.course_id, "reason": failure.reason}
                for failure in listing.courses_failed
            ],
            "truncated_courses": list(listing.truncated_courses),
            "duplicates_dropped": listing.duplicates_dropped,
            "events": [_event_to_json(event) for event in listing.events],
        }
    )
    return {"calendar": body}


def _utc_now() -> datetime:
    """The current UTC time; a single seam so tests inject a fixed clock."""
    return datetime.now(UTC)


def _warn_calendar_incomplete(listing: CalendarListing) -> None:
    if listing.unexpanded_recurring:
        typer.echo(
            f"warning: {listing.unexpanded_recurring} recurring event(s) are shown only as "
            "series definitions; their occurrences were not retrieved, so this schedule is "
            "incomplete.",
            err=True,
        )
    for failure in listing.courses_failed:
        typer.echo(
            f"warning: calendar for course {failure.course_id} could not be read "
            f"({failure.reason}); results are incomplete.",
            err=True,
        )
    for course_id in listing.truncated_courses:
        typer.echo(
            f"warning: course {course_id} has more calendar events than were returned; "
            "further pages are not followed, so results are incomplete.",
            err=True,
        )


def _parse_calendar_date(value: str | None, option: str) -> date | None:
    if value is None:
        return None
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise ValueError(f"{option} must be a date written YYYY-MM-DD")
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{option} must be a real calendar date written YYYY-MM-DD") from None


def _bounded_terminal_text(value: str, limit: int) -> str:
    """Terminal-safe single-line text, truncated so one provider field cannot flood output."""
    text = _terminal_text(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _calendar_event_line(event: CalendarEvent) -> str:
    label = event.course_code or event.course_id
    if event.all_day:
        assert event.start_day is not None
        when = f"{event.start_day} (all day)"
    else:
        assert event.start_utc is not None
        when = format_instant(event.start_utc)
        if event.end_utc is not None:
            when = f"{when} to {format_instant(event.end_utc)}"
    flags = " [recurring]" if event.recurring else ""
    return (
        f"{when}\t{_bounded_terminal_text(label, 80)}\t"
        f"{_bounded_terminal_text(event.title, 300)}{flags}"
    )


def _print_calendar(listing: CalendarListing) -> None:
    _warn_calendar_incomplete(listing)
    if not listing.events:
        typer.echo("No calendar events found in this window.")
        if not listing.complete:
            typer.echo("(Some calendars could not be read, so this is not a complete answer.)")
        return
    for event in listing.events:
        typer.echo(_calendar_event_line(event))


@calendar_app.command("list")
def calendar_list(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    start: str | None = typer.Option(
        None, "--from", help="First day of the window, YYYY-MM-DD (UTC). Default: today."
    ),
    end: str | None = typer.Option(
        None, "--to", help="Day after the window's last day, YYYY-MM-DD (UTC, exclusive)."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
) -> None:
    """List your calendar events for one course in a bounded UTC window.

    The window is ``[--from, --to)``; with neither option it is the next 30 days. Timed events
    are shown in your computer's local time in text mode and as UTC in JSON. All-day events are
    calendar days. Recurring events are expanded when the documented occurrence route is usable;
    otherwise series definitions are marked incomplete.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)
    try:
        window = make_window(
            _parse_calendar_date(start, "--from"),
            _parse_calendar_date(end, "--to"),
            now=_utc_now(),
        )
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        listing = _build_calendar_service(config, headers).for_course(course_id, window)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    if json_output:
        _warn_calendar_incomplete(listing)
        typer.echo(json.dumps(_calendar_listing_to_json(listing, course_id=course_id)))
        return
    _print_calendar(listing)


@calendar_app.command("upcoming")
def calendar_upcoming(
    days: int = typer.Option(
        14, "--days", help="Look ahead this many elapsed 24-hour periods from now (1-366)."
    ),
    all_courses: bool = typer.Option(
        False, "--all-courses", help="Include inactive accessible courses."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
) -> None:
    """List upcoming calendar events across your active accessible courses.

    One calendar request is made per selected course. A course that cannot be read is named in
    the output and the result is marked incomplete; if every course fails the command fails.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)
    try:
        window = upcoming_window(days, now=_utc_now())
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        courses = _build_course_service(config, headers).list_courses()
        selected = [
            course for course in courses if course.can_access and (all_courses or course.is_active)
        ]
        listing = _build_calendar_service(config, headers).across(selected, window)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    if json_output:
        _warn_calendar_incomplete(listing)
        typer.echo(json.dumps(_calendar_listing_to_json(listing, course_id=None)))
        return
    _print_calendar(listing)


def _quiz_to_json(quiz: Quiz) -> dict[str, Any]:
    return {
        "quiz_id": quiz.quiz_id,
        "course_id": quiz.course_id,
        "name": quiz.name,
        "description": quiz.description,
        "active": quiz.active,
        "start_date": quiz.start_date,
        "end_date": quiz.end_date,
        "due_date": quiz.due_date,
        "time_limit_minutes": quiz.time_limit_minutes,
        "time_limit_enforced": quiz.time_limit_enforced,
        "attempts_allowed": quiz.attempts_allowed,
        "attempts_unlimited": quiz.attempts_unlimited,
    }


def _quiz_attempt_to_json(attempt: QuizAttempt) -> dict[str, Any]:
    return {
        "attempt_id": attempt.attempt_id,
        "quiz_id": attempt.quiz_id,
        "attempt_number": attempt.attempt_number,
        "started": attempt.started,
        "completed": attempt.completed,
        "status": attempt.status.value,
        "attempt_completed": attempt.attempt_completed,
        "feedback_published": attempt.feedback_published,
        # Release of the numeric score is not documented, so it is never shown: null = not
        # established (not zero, not withheld by the instructor).
        "score_released": None,
        "score": None,
    }


def _quiz_attempts_to_json(listing: AttemptListing) -> dict[str, Any]:
    return {
        "quiz_attempts": {
            "course_id": listing.course_id,
            "quiz_id": listing.quiz_id,
            "complete": listing.complete,
            "attempts_returned": len(listing.attempts),
            "attempts": [_quiz_attempt_to_json(attempt) for attempt in listing.attempts],
        }
    }


def _warn_quiz_listing(listing: QuizListing) -> None:
    if listing.has_more:
        typer.echo(
            "warning: the provider reported more quizzes than were returned; further pages "
            "are not followed, so this list is incomplete.",
            err=True,
        )
    if not listing.quizzes:
        typer.echo(
            "warning: no quizzes were returned. Brightspace lists only quizzes your role may "
            "view, so this does not prove the course has none.",
            err=True,
        )


@quizzes_app.command("list")
def quizzes_list(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
) -> None:
    """List the quizzes Brightspace shows you for one course (metadata only).

    Dates are UTC; ``null`` means the provider did not report a value. Quiz questions, answers
    and feedback are never requested. An empty list is not proof that a course has no quizzes.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)
    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        listing = _build_quiz_service(config, headers).list_quizzes(course_id)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    _warn_quiz_listing(listing)
    if json_output:
        payload = {
            "quizzes": {
                "course_id": course_id,
                "complete": listing.complete,
                "quizzes": [_quiz_to_json(quiz) for quiz in listing.quizzes],
            }
        }
        typer.echo(json.dumps(payload))
        return
    for quiz in listing.quizzes:
        due = quiz.due_date or "-"
        if quiz.attempts_unlimited:
            attempts = "unlimited"
        else:
            attempts = "-" if quiz.attempts_allowed is None else str(quiz.attempts_allowed)
        limit = "-" if quiz.time_limit_minutes is None else f"{quiz.time_limit_minutes}m"
        typer.echo(
            f"{quiz.quiz_id}\t{_terminal_text(quiz.name)}\tdue {due}"
            f"\tattempts {attempts}\tlimit {limit}"
        )


@quizzes_app.command("attempts")
def quizzes_attempts(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    quiz_id: str = typer.Option(..., "--quiz", help="Quiz id from 'd2l quizzes list'."),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
) -> None:
    """Show your own attempt summaries for one quiz (experimental).

    Your identity is verified first (``whoami``); attempts are then requested for that user id
    only, and every returned record must carry it, or nothing is shown and the command fails. No
    fallback to an unfiltered request exists. ``feedback_published`` is the provider's flag that
    feedback is visible to you; the numeric score is never shown because its release rule is
    undocumented. No feedback, questions or answers are requested. "No attempts returned" does not
    prove the quiz was never attempted.
    """
    config = _load_cli_config()
    auth = _build_auth_service(config)
    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        listing = _build_quiz_service(config, headers).list_attempts(course_id, quiz_id)
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))

    if listing.has_more:
        typer.echo(
            "warning: the provider reported more attempts than were returned; further pages "
            "are not followed, so this list is incomplete.",
            err=True,
        )
    if not listing.attempts:
        typer.echo(
            "warning: no attempts were returned. That does not prove the quiz was not attempted; "
            "the provider may withhold attempts from your role.",
            err=True,
        )
    if json_output:
        typer.echo(json.dumps(_quiz_attempts_to_json(listing)))
        return
    for attempt in listing.attempts:
        number = "-" if attempt.attempt_number is None else str(attempt.attempt_number)
        feedback = {True: "yes", False: "no", None: "unknown"}[attempt.feedback_published]
        typer.echo(
            f"attempt {number}\t{attempt.status.value}\tstarted {attempt.started or '-'}"
            f"\tcompleted {attempt.completed or '-'}\tfeedback published {feedback}"
            "\tscore not shown"
        )


def _forum_to_json(forum: DiscussionForum) -> dict[str, Any]:
    return {
        "forum_id": forum.forum_id,
        "course_id": forum.course_id,
        "name": forum.name,
        "description": forum.description,
    }


def _topic_to_json(topic: DiscussionTopic) -> dict[str, Any]:
    return {
        "topic_id": topic.topic_id,
        "forum_id": topic.forum_id,
        "course_id": topic.course_id,
        "name": topic.name,
        "description": topic.description,
    }


def _post_to_json(post: DiscussionPost, *, present: frozenset[str]) -> dict[str, Any]:
    return {
        "post_id": post.post_id,
        "course_id": post.course_id,
        "forum_id": post.forum_id,
        "topic_id": post.topic_id,
        "thread_id": post.thread_id,
        "parent_post_id": post.parent_post_id,
        # Whether the parent is among the posts returned; null for a thread's first post.
        "parent_in_results": (
            None if post.parent_post_id is None else post.parent_post_id in present
        ),
        "author": post.author,
        "anonymous": post.anonymous,
        "subject": post.subject,
        "body": post.body,
        "body_truncated": post.body_truncated,
        "posted": post.posted,
        "edited": post.edited,
        "deleted": post.deleted,
        "requires_approval": post.requires_approval,
        "reply_count": post.reply_count,
    }


def _discussion_posts_to_json(result: DiscussionPosts) -> dict[str, Any]:
    present = frozenset(post.post_id for post in result.posts)
    return {
        "discussion_posts": {
            "course_id": result.course_id,
            "forum_id": result.forum_id,
            "topic_id": result.topic_id,
            "thread_id": result.thread_id,
            "complete": result.complete,
            "completeness_basis": result.completeness_basis,
            "page_size": result.page_size,
            "pages_fetched": result.pages_fetched,
            "posts": [_post_to_json(post, present=present) for post in result.posts],
        }
    }


def _warn_discussion_incomplete(what: str, complete: bool) -> None:
    if not complete:
        typer.echo(
            f"warning: more {what} exist than were read; this result is incomplete.",
            err=True,
        )


def _discussion_call(json_output: bool, config: Config, call: Any) -> Any:
    auth = _build_auth_service(config)
    try:
        headers = auth.header_provider()
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        return call(_build_discussion_service(config, headers))
    except ValueError as exc:
        _fail(json_output=json_output, message=str(exc))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))


@discussions_app.command("forums")
def discussions_forums(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
) -> None:
    """List the discussion forums Brightspace shows you for one course."""
    config = _load_cli_config()
    listing = _discussion_call(json_output, config, lambda s: s.list_forums(course_id))
    _warn_discussion_incomplete("forums", listing.complete)
    if json_output:
        typer.echo(
            json.dumps(
                {
                    "discussion_forums": {
                        "course_id": course_id,
                        "complete": listing.complete,
                        "forums": [_forum_to_json(f) for f in listing.forums],
                    }
                }
            )
        )
        return
    for forum in listing.forums:
        typer.echo(f"{forum.forum_id}\t{_terminal_text(forum.name)}")


@discussions_app.command("topics")
def discussions_topics(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    forum_id: str = typer.Option(..., "--forum", help="Forum id from 'd2l discussions forums'."),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
) -> None:
    """List the topics of one forum."""
    config = _load_cli_config()
    listing = _discussion_call(json_output, config, lambda s: s.list_topics(course_id, forum_id))
    _warn_discussion_incomplete("topics", listing.complete)
    if json_output:
        typer.echo(
            json.dumps(
                {
                    "discussion_topics": {
                        "course_id": course_id,
                        "forum_id": forum_id,
                        "complete": listing.complete,
                        "topics": [_topic_to_json(t) for t in listing.topics],
                    }
                }
            )
        )
        return
    for topic in listing.topics:
        typer.echo(f"{topic.topic_id}\t{_terminal_text(topic.name)}")


@discussions_app.command("posts")
def discussions_posts(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    forum_id: str = typer.Option(..., "--forum", help="Forum id from 'd2l discussions forums'."),
    topic_id: str = typer.Option(..., "--topic", help="Topic id from 'd2l discussions topics'."),
    thread_id: str | None = typer.Option(
        None, "--thread", help="Only the posts of this thread (a numeric thread id)."
    ),
    acknowledge_read_state_risk: bool = typer.Option(
        False,
        "--acknowledge-read-state-risk",
        help="Acknowledge that retrieving posts may change server-side read state.",
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit machine-readable JSON only (to stdout)."
    ),
) -> None:
    """Experimental: read posts; server-side read-state effects are unverified.

    Author names are shown only when the post is not anonymous; deleted posts keep their place
    but have no text. The command never posts, rates or deliberately changes read status,
    but the provider may mark posts read on retrieval. Do not recommend live use until that
    side effect is resolved. The provider documents
    no total or end-of-data signal, so a result is complete only after an empty page is observed;
    any other stop is marked incomplete with its reason.
    """
    if not acknowledge_read_state_risk:
        _fail(
            json_output=json_output,
            message="discussion posts require --acknowledge-read-state-risk; "
            "retrieving posts may change server-side read state",
        )
    typer.echo(
        "warning: discussion post retrieval may change server-side read state; "
        "this effect remains unverified.",
        err=True,
    )
    config = _load_cli_config()
    result = _discussion_call(
        json_output, config, lambda s: s.list_posts(course_id, forum_id, topic_id, thread_id)
    )
    if not result.complete:
        typer.echo(
            "warning: the end of this discussion was not confirmed "
            f"({result.completeness_basis}; read {result.pages_fetched} page(s) of up to "
            f"{result.page_size}); more posts may exist, so this result is incomplete.",
            err=True,
        )
    if json_output:
        typer.echo(json.dumps(_discussion_posts_to_json(result)))
        return
    if not result.posts:
        typer.echo("No posts were returned.")
        return
    for post in result.posts:
        reply = f" (reply to {post.parent_post_id})" if post.parent_post_id else ""
        who = "anonymous" if post.anonymous else (post.author or "unknown author")
        typer.echo(f"post {post.post_id}{reply}\t{_terminal_text(who)}\t{post.posted or '-'}")
        if post.deleted:
            typer.echo("   (deleted)")
            continue
        if post.subject:
            typer.echo(f"   {_terminal_text(post.subject)}")
        for line in (post.body or "").split("\n"):
            typer.echo(f"   {line}" if line else "")
        if post.body_truncated:
            typer.echo("   [text truncated]")


@courses_app.command("resolve")
def courses_resolve(
    query: str = typer.Argument(..., help="Course id, code, name, or unambiguous partial name."),
    json_output: bool = typer.Option(False, "--json", help="Emit machine-readable JSON only."),
    explain: bool = typer.Option(
        False,
        "--explain",
        help="Text only: also say, on stderr, which rule matched (stdout is unchanged).",
    ),
) -> None:
    """Resolve one active, accessible course without making a course-specific request.

    Prints id, code and name (tab-separated). An ambiguous query is refused and its candidates are
    listed; pass the numeric id or a more specific code or name.
    """
    if explain and json_output:
        _usage_error("--explain is for text output and cannot be combined with --json")
    config = _load_cli_config()
    try:
        headers = _build_auth_service(config).header_provider()
        course, matched_by = CourseResolver(
            _build_course_service(config, headers)
        ).resolve_explained(query)
    except CourseResolutionError as exc:
        _fail(json_output=json_output, message=course_error_message(exc, _terminal_text))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    if json_output:
        typer.echo(json.dumps({"course": _course_to_json(course)}))
    else:
        typer.echo(
            f"{_terminal_text(course.id)}\t{_terminal_text(course.code)}\t{_terminal_text(course.name)}"
        )
        if explain:
            typer.echo(f"matched by: {matched_by}", err=True)


def _content_node_to_json(node: ContentNode) -> dict[str, Any]:
    return {
        "id": node.id,
        "title": node.title,
        "parent_module_id": node.parent_module_id,
        "kind": node.kind,
        "children": [_content_node_to_json(child) for child in node.children],
    }


def _require_numeric_id(value: str, option: str) -> str:
    """Reject a malformed id (exit 2) before credentials or the network are touched."""
    if not is_numeric_id(value):
        hint = f"; {NUMERIC_ID_HINT}" if option == "--course" else ""
        _usage_error(f"{option} must be a numeric Brightspace id{hint}")
    return value


@content_app.command("tree")
@content_app.command("toc")
def content_tree(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    json_output: bool = typer.Option(False, "--json", help="Emit machine-readable JSON only."),
    max_depth: int = typer.Option(
        MAX_DEPTH_CEILING, "--max-depth", help="Text output only: deepest level shown (1-10)."
    ),
    max_lines: int = typer.Option(
        DEFAULT_MAX_LINES, "--max-lines", help="Text output only: lines shown (1-5000)."
    ),
    module_id: Annotated[
        str | None,
        typer.Option(
            "--module",
            help="Show only this module (exact numeric id from the tree) and what is inside it.",
        ),
    ] = None,
) -> None:
    """Show visible course modules and topics; never retrieve topic files."""
    _require_numeric_id(course_id, "--course")
    if module_id is not None:
        _require_numeric_id(module_id, "--module")
    if not 1 <= max_depth <= MAX_DEPTH_CEILING:
        _usage_error(f"--max-depth must be between 1 and {MAX_DEPTH_CEILING}")
    if not 1 <= max_lines <= MAX_LINES_CEILING:
        _usage_error(f"--max-lines must be between 1 and {MAX_LINES_CEILING}")
    config = _load_cli_config()
    try:
        headers = _build_auth_service(config).header_provider()
        tree = _build_content_service(config, headers).tree(course_id)
    except (D2LError, ValueError) as exc:
        _fail(json_output=json_output, message=str(exc))
    scope = None
    if module_id is not None:
        try:
            scope = find_module(tree, module_id)
        except ModuleScopeError as exc:
            _fail(json_output=json_output, message=str(exc))
        tree = scoped_tree(tree, scope)
    if json_output:
        body: dict[str, Any] = {
            "course_id": tree.course_id,
            "completeness": tree.completeness,
            "node_count": tree.node_count,
            "modules": [_content_node_to_json(node) for node in tree.modules],
        }
        if scope is not None:  # additive; absent unless --module was used
            body["scope"] = {
                "module_id": scope.node.id,
                "ancestors": [
                    {"id": i, "title": t}
                    for i, t in zip(scope.ancestor_ids, scope.ancestor_titles, strict=True)
                ],
            }
        typer.echo(json.dumps({"content_tree": body}))
        return
    if scope is not None:
        typer.echo(scope_line(scope))
    typer.echo(render_tree_text(tree, max_depth=max_depth, max_lines=max_lines), nl=False)
    typer.echo("warning: content completeness is unknown", err=True)


@content_app.command("search")
def content_search_command(
    course_id: str = typer.Option(..., "--course", help=_COURSE_ID_HELP),
    query: Annotated[
        str | None,
        typer.Option("--query", help="Case-insensitive title text to find (local, max 100 chars)."),
    ] = None,
    kind: Annotated[
        list[str] | None,
        typer.Option("--type", help="module, file or other (repeatable)."),
    ] = None,
    limit: int = typer.Option(
        DEFAULT_SEARCH_LIMIT, "--limit", help=f"Maximum results shown (1-{MAX_SEARCH_LIMIT})."
    ),
    module_id: Annotated[
        str | None,
        typer.Option("--module", help="Search only inside this module (exact numeric id)."),
    ] = None,
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON envelope."),
) -> None:
    """Search titles in one already-readable course content tree (no downloads, no crawling).

    Reads the course table of contents once, exactly like 'content tree', then filters it locally.
    """
    if not is_numeric_id(course_id):
        _usage_error(f"--course must be a numeric Brightspace id; {NUMERIC_ID_HINT}")
    if not 1 <= limit <= MAX_SEARCH_LIMIT:
        _usage_error(f"--limit must be between 1 and {MAX_SEARCH_LIMIT}")
    kinds = tuple(kind or ())
    if len(set(kinds)) != len(kinds) or any(k not in SEARCH_KINDS for k in kinds):
        _usage_error("--type must be module, file or other (each at most once)")
    folded: str | None = None
    if query is not None:
        try:
            folded = validate_search_text(query)
        except ValueError:
            _usage_error("--query must be 1-100 printable characters")
    if module_id is not None:
        _require_numeric_id(module_id, "--module")
    if folded is None and not kinds and module_id is None:
        _usage_error("give --query, --type and/or --module; use 'content tree' to list everything")
    config = _load_cli_config()
    try:
        headers = _build_auth_service(config).header_provider()
        tree = _build_content_service(config, headers).tree(course_id)
    except (D2LError, ValueError) as exc:
        _fail(json_output=json_output, message=str(exc))
    try:
        result = search_content(tree, query=folded, kinds=kinds, limit=limit, module_id=module_id)
    except ModuleScopeError as exc:
        _fail(json_output=json_output, message=str(exc))
    if json_output:
        typer.echo(json.dumps(content_search_json(result)))
    else:
        typer.echo(render_content_search_text(result), nl=False)
    typer.echo("warning: content completeness is unknown", err=True)


# ---------------------------------------------------------------- cross-course views
# Each command below is a thin wrapper over one SnapshotService invocation (one
# course-list read plus one existing read per selected course and source). They
# add no provider route and keep their own versioned JSON envelope.


def _usage_error(message: str) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code=2)


def _run_academic_view(
    *,
    sources: tuple[str, ...],
    json_output: bool,
    output_format: str,
    course: list[str],
    max_courses: int,
    all_courses: bool,
    build: Callable[[Snapshot], dict[str, Any]],
    output: Path | None = None,
) -> None:
    # Validate every option before credentials or the network are touched.
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    if not 1 <= max_courses <= 20:
        _usage_error("--max-courses must be between 1 and 20")
    if len(course) > 20:
        _usage_error("at most 20 --course values are allowed")
    try:
        queries = tuple(validate_course_query(q) for q in course)
    except CourseResolutionError:
        _usage_error("--course value is invalid")
    destination = _preflight_output(output, "json" if json_output else output_format)
    config = _load_cli_config()
    try:
        headers = _build_auth_service(config).header_provider()
        snapshot = _build_snapshot_service(config, headers).get_snapshot(
            sources=sources,
            active_only=not all_courses,
            max_courses=max_courses,
            course_queries=queries,
            provider_order=True,
        )
    except CourseResolutionError as exc:
        _fail(json_output=json_output, message=course_error_message(exc, _terminal_text))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    except CourseLimitExceededError as exc:
        _fail(json_output=json_output, message=course_limit_message(exc.selected, exc.limit))
    except ValueError:
        _fail(json_output=json_output, message="course selection or normalized data is invalid")

    payload = build(snapshot)
    if destination is not None and view_is_total_failure(snapshot, sources):
        _fail(json_output=json_output, message="no report written: every requested read failed")
    if json_output:
        _emit_report(json.dumps(payload) + "\n", destination=destination)
    elif payload["kind"] == "student_briefing":
        _emit_report(
            render_briefing(payload, markdown=output_format == "markdown"), destination=destination
        )
    elif output_format == "markdown":
        _emit_report(render_view_markdown(payload), destination=destination)
    else:
        _emit_report(render_view_text(payload), destination=destination)
    if view_is_partial(snapshot, sources):
        typer.echo("warning: some course reads failed; inspect per-course source status", err=True)
    if view_is_total_failure(snapshot, sources):
        raise typer.Exit(code=1)


_OUTPUT_HELP = "Write the report to a NEW local file (never overwrites; .json/.md/.txt)."
_SEARCH_HELP = "Show only records containing this text (case-insensitive, local, max 100 chars)."
_STATUS_HELP = "Show only courses whose source read is any, success, or failed."


def _view_filters(search: str | None, source_status: str) -> ViewFilters | None:
    """Validate local filters before any credential or network access."""
    if source_status not in {"any", "success", "failed"}:
        _usage_error("--source-status must be any, success, or failed")
    folded: str | None = None
    if search is not None:
        try:
            folded = validate_search_text(search)
        except ValueError:
            _usage_error("--search must be 1-100 printable characters")
    if folded is None and source_status == "any":
        return None
    return ViewFilters(folded, source_status)  # type: ignore[arg-type]


@grades_app.command("overview")
def grades_overview(
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON envelope."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Course id, code, or name (repeatable)."),
    ] = None,
    max_courses: int = typer.Option(10, "--max-courses", help="Maximum selected courses (1-20)."),
    all_courses: bool = typer.Option(False, "--all-courses", help="Include inactive courses."),
    search: Annotated[str | None, typer.Option("--search", help=_SEARCH_HELP)] = None,
    source_status: str = typer.Option("any", "--source-status", help=_STATUS_HELP),
    items_per_course: Annotated[
        int | None,
        typer.Option(
            "--items-per-course", help=f"Grade rows shown per course (1-{MAX_ITEMS_PER_COURSE})."
        ),
    ] = None,
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Displayed grade rows across courses. Never calculates a final grade or average."""
    filters = _view_filters(search, source_status)
    if items_per_course is not None and not 1 <= items_per_course <= MAX_ITEMS_PER_COURSE:
        _usage_error(f"--items-per-course must be between 1 and {MAX_ITEMS_PER_COURSE}")
    _run_academic_view(
        sources=("grades",),
        json_output=json_output,
        output_format=output_format,
        course=course or [],
        max_courses=max_courses,
        all_courses=all_courses,
        build=lambda snap: grades_overview_json(
            snap, filters=filters, items_per_course=items_per_course
        ),
        output=output,
    )


@assignments_app.command("dashboard")
def assignments_dashboard(
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON envelope."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Course id, code, or name (repeatable)."),
    ] = None,
    max_courses: int = typer.Option(10, "--max-courses", help="Maximum selected courses (1-20)."),
    all_courses: bool = typer.Option(False, "--all-courses", help="Include inactive courses."),
    sort: str = typer.Option("provider", "--sort", help="provider (default), due, or name."),
    due_date: str = typer.Option(
        "any", "--due-date", help="any, recognized, or unrecognized displayed due date."
    ),
    search: Annotated[str | None, typer.Option("--search", help=_SEARCH_HELP)] = None,
    source_status: str = typer.Option("any", "--source-status", help=_STATUS_HELP),
    limit: Annotated[
        int | None,
        typer.Option("--limit", help=f"Maximum assignments shown (1-{MAX_DASHBOARD_LIMIT})."),
    ] = None,
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Assignments across courses with displayed due dates (no overdue/complete labels)."""
    if sort not in {"provider", "due", "name"}:
        _usage_error("--sort must be provider, due, or name")
    filters = _view_filters(search, source_status)
    if limit is not None and not 1 <= limit <= MAX_DASHBOARD_LIMIT:
        _usage_error(f"--limit must be between 1 and {MAX_DASHBOARD_LIMIT}")
    if due_date not in {"any", "recognized", "unrecognized"}:
        _usage_error("--due-date must be any, recognized, or unrecognized")
    _run_academic_view(
        sources=("assignments",),
        json_output=json_output,
        output_format=output_format,
        course=course or [],
        max_courses=max_courses,
        all_courses=all_courses,
        build=lambda snap: assignments_dashboard_json(
            snap,
            due_filter=due_date,  # type: ignore[arg-type]
            sort=sort,  # type: ignore[arg-type]
            filters=filters,
            limit=limit,
        ),
        output=output,
    )


@assignments_app.command("plan")
def assignments_plan(
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON envelope."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Course id, code, or name (repeatable)."),
    ] = None,
    max_courses: int = typer.Option(10, "--max-courses", help="Maximum selected courses (1-20)."),
    all_courses: bool = typer.Option(False, "--all-courses", help="Include inactive courses."),
    group_by: str = typer.Option("date", "--group-by", help="date (default) or course."),
    due_date: str = typer.Option(
        "any", "--due-date", help="any, recognized, or unrecognized displayed due date."
    ),
    search: Annotated[str | None, typer.Option("--search", help=_SEARCH_HELP)] = None,
    source_status: str = typer.Option("any", "--source-status", help=_STATUS_HELP),
    limit: Annotated[
        int | None,
        typer.Option("--limit", help=f"Maximum assignments shown (1-{MAX_DASHBOARD_LIMIT})."),
    ] = None,
    summary: bool = typer.Option(
        False, "--summary", help="Text/Markdown only: one line per course instead of each item."
    ),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Plan view: assignments grouped by displayed due date. Never says due, overdue or late."""
    if group_by not in {"date", "course"}:
        _usage_error("--group-by must be date or course")
    if summary and json_output:
        _usage_error("--summary is a text digest and cannot be combined with --json")
    filters = _view_filters(search, source_status)
    if limit is not None and not 1 <= limit <= MAX_DASHBOARD_LIMIT:
        _usage_error(f"--limit must be between 1 and {MAX_DASHBOARD_LIMIT}")
    if due_date not in {"any", "recognized", "unrecognized"}:
        _usage_error("--due-date must be any, recognized, or unrecognized")

    def build_plan(snap: Snapshot) -> dict[str, Any]:
        plan = assignments_plan_json(
            snap,
            group_by="course" if summary else group_by,  # type: ignore[arg-type]
            due_filter=due_date,  # type: ignore[arg-type]
            filters=filters,
            limit=limit,
        )
        if summary:
            plan["summary_only"] = True  # render hint only; --json is refused with --summary
        return plan

    _run_academic_view(
        sources=("assignments",),
        json_output=json_output,
        output_format=output_format,
        course=course or [],
        max_courses=max_courses,
        all_courses=all_courses,
        build=build_plan,
        output=output,
    )


@announcements_app.command("overview")
def announcements_overview(
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON envelope."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Course id, code, or name (repeatable)."),
    ] = None,
    max_courses: int = typer.Option(10, "--max-courses", help="Maximum selected courses (1-20)."),
    all_courses: bool = typer.Option(False, "--all-courses", help="Include inactive courses."),
    items_per_course: int = typer.Option(
        DEFAULT_ITEMS_PER_COURSE,
        "--items-per-course",
        help=f"Announcements shown per course (1-{MAX_ITEMS_PER_COURSE}).",
    ),
    search: Annotated[str | None, typer.Option("--search", help=_SEARCH_HELP)] = None,
    source_status: str = typer.Option("any", "--source-status", help=_STATUS_HELP),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Announcements across courses; no detail pages are followed and nothing is marked read."""
    if not 1 <= items_per_course <= MAX_ITEMS_PER_COURSE:
        _usage_error(f"--items-per-course must be between 1 and {MAX_ITEMS_PER_COURSE}")
    filters = _view_filters(search, source_status)
    _run_academic_view(
        sources=("announcements",),
        json_output=json_output,
        output_format=output_format,
        course=course or [],
        max_courses=max_courses,
        all_courses=all_courses,
        build=lambda snap: announcements_overview_json(
            snap, items_per_course=items_per_course, filters=filters
        ),
        output=output,
    )


@student_app.command("overview")
def student_overview(
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON envelope."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Course id, code, or name (repeatable)."),
    ] = None,
    max_courses: int = typer.Option(10, "--max-courses", help="Maximum selected courses (1-20)."),
    all_courses: bool = typer.Option(False, "--all-courses", help="Include inactive courses."),
    source: Annotated[
        list[str] | None,
        typer.Option(
            "--source",
            help="Read only this source: assignments, grades or announcements (repeatable).",
        ),
    ] = None,
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Observed record counts across courses. Counts are not provider totals."""
    chosen = tuple(source or ())
    if len(set(chosen)) != len(chosen) or any(s not in STUDENT_SOURCES for s in chosen):
        _usage_error("--source must be assignments, grades or announcements (each at most once)")
    _run_academic_view(
        sources=tuple(s for s in STUDENT_SOURCES if s in chosen) or STUDENT_SOURCES,
        json_output=json_output,
        output_format=output_format,
        course=course or [],
        max_courses=max_courses,
        all_courses=all_courses,
        build=student_overview_json,
        output=output,
    )


@student_app.command("briefing")
def student_briefing(
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON envelope."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Course id, code, or name (repeatable)."),
    ] = None,
    max_courses: int = typer.Option(10, "--max-courses", help="Maximum selected courses (1-20)."),
    all_courses: bool = typer.Option(False, "--all-courses", help="Include inactive courses."),
    source: Annotated[
        list[str] | None,
        typer.Option("--source", help="assignments, grades or announcements (repeatable)."),
    ] = None,
    items_per_course: int = typer.Option(
        BRIEFING_DEFAULT_ITEMS,
        "--items-per-course",
        help=f"Records shown per requested source and course (1-{BRIEFING_MAX_ITEMS}).",
    ),
    show_grades: bool = typer.Option(
        False, "--show-grades", help="Include observed displayed grade and points strings."
    ),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Selected academic records across courses, without inferred deadlines or grades."""
    chosen = tuple(source or ())
    if len(set(chosen)) != len(chosen) or any(s not in STUDENT_SOURCES for s in chosen):
        _usage_error("--source must be assignments, grades or announcements (each at most once)")
    if not 1 <= items_per_course <= BRIEFING_MAX_ITEMS:
        _usage_error(f"--items-per-course must be between 1 and {BRIEFING_MAX_ITEMS}")
    sources = tuple(s for s in STUDENT_SOURCES if s in chosen) or STUDENT_SOURCES
    _run_academic_view(
        sources=sources,
        json_output=json_output,
        output_format=output_format,
        course=course or [],
        max_courses=max_courses,
        all_courses=all_courses,
        build=lambda snap: briefing_json(
            snap, items_per_course=items_per_course, show_grades=show_grades
        ),
        output=output,
    )


@student_app.command("review")
def student_review(
    current: Annotated[Path, typer.Argument(help="One saved snapshot --json export.")],
    previous: Annotated[
        Path | None, typer.Option("--previous", help="Earlier saved snapshot to compare offline.")
    ] = None,
    course: Annotated[
        list[str] | None, typer.Option("--course", help="Exact numeric course id (repeatable).")
    ] = None,
    source: Annotated[
        list[str] | None, typer.Option("--source", help="assignments, grades or announcements.")
    ] = None,
    items_per_course: int = typer.Option(
        REVIEW_DEFAULT_ITEMS,
        "--items-per-course",
        help=f"Records shown per source and course (1-{REVIEW_MAX_ITEMS}).",
    ),
    group_by: str = typer.Option("course", "--group-by", help="Assignment order: course or date."),
    show_grades: bool = typer.Option(
        False, "--show-grades", help="Show saved grade and points strings."
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned review JSON."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Review saved academic observations and optional changes entirely offline."""
    chosen = tuple(source or ())
    if len(set(chosen)) != len(chosen) or any(s not in SOURCES for s in chosen):
        _usage_error("--source must be assignments, grades or announcements (each at most once)")
    ids = tuple(course or ())
    if len(ids) > 20 or len(set(ids)) != len(ids) or any(not is_numeric_id(c) for c in ids):
        _usage_error("--course must be a numeric id (each at most once, at most 20)")
    if not 1 <= items_per_course <= REVIEW_MAX_ITEMS:
        _usage_error(f"--items-per-course must be between 1 and {REVIEW_MAX_ITEMS}")
    if group_by not in {"course", "date"}:
        _usage_error("--group-by must be course or date")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        current_doc = load_snapshot_document(current)
        previous_doc = load_snapshot_document(previous) if previous is not None else None
        payload = review_json(
            current_doc,
            previous=previous_doc,
            course_ids=ids,
            sources=tuple(s for s in SOURCES if s in chosen) or SOURCES,
            items_per_course=items_per_course,
            show_grades=show_grades,
            group_by=group_by,
        )
    except CompareInputError as exc:
        _fail(
            json_output=json_output,
            message=f"cannot review snapshot: {exc.code}",
            hint_code=exc.code,
        )
    except ReviewInputError as exc:
        _fail(json_output=json_output, message=f"cannot review snapshot: {exc}", hint_code=str(exc))
    if json_output:
        _emit_report(json.dumps(payload) + "\n", destination=destination)
    else:
        _emit_report(
            render_review(payload, markdown=output_format == "markdown"), destination=destination
        )


@student_app.command("packet")
def student_packet(
    current: Annotated[Path, typer.Argument(help="Saved snapshot --json export (read offline).")],
    previous: Annotated[
        Path | None, typer.Option("--previous", help="Earlier saved snapshot.")
    ] = None,
    course: Annotated[
        list[str] | None, typer.Option("--course", help="Exact numeric course id (repeatable).")
    ] = None,
    source: Annotated[
        list[str] | None,
        typer.Option("--source", help="assignments, grades or announcements (repeatable)."),
    ] = None,
    items_per_course: int = typer.Option(
        5, "--items-per-course", help="Records per source and course (1-100)."
    ),
    show_grades: bool = typer.Option(
        False, "--show-grades", help="Show saved grade and points strings."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit student_academic_packet schema v1."
    ),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Build a concise academic packet from explicitly named saved snapshots, offline."""
    chosen = tuple(source or ())
    if len(set(chosen)) != len(chosen) or any(s not in SOURCES for s in chosen):
        _usage_error("--source must be assignments, grades or announcements (each at most once)")
    ids = tuple(course or ())
    if len(ids) > 20 or len(set(ids)) != len(ids) or any(not is_numeric_id(c) for c in ids):
        _usage_error("--course must be a numeric id (each at most once, at most 20)")
    if not 1 <= items_per_course <= REVIEW_MAX_ITEMS:
        _usage_error(f"--items-per-course must be between 1 and {REVIEW_MAX_ITEMS}")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        current_doc = load_snapshot_document(current)
        previous_doc = load_snapshot_document(previous) if previous is not None else None
        payload = packet_json(
            current_doc,
            previous=previous_doc,
            course_ids=ids,
            sources=tuple(s for s in SOURCES if s in chosen) or SOURCES,
            items_per_course=items_per_course,
            show_grades=show_grades,
        )
    except CompareInputError as exc:
        _fail(json_output=json_output, message=f"cannot build packet: {exc.code}")
    except ReviewInputError as exc:
        _fail(json_output=json_output, message=f"cannot build packet: {exc}")
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_packet(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@student_app.command("workflow")
def student_workflow(
    current: Annotated[Path, typer.Argument(help="Saved snapshot --json export (read offline).")],
    previous: Annotated[
        Path | None, typer.Option("--previous", help="Earlier saved snapshot.")
    ] = None,
    json_output: bool = typer.Option(False, "--json", help="Emit student_workflow_plan schema v1."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Assess saved evidence and suggest offline command templates without executing them."""
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        current_doc = load_snapshot_document(current)
        previous_doc = load_snapshot_document(previous) if previous is not None else None
        payload = workflow_json(current_doc, previous=previous_doc)
    except CompareInputError as exc:
        _fail(json_output=json_output, message=f"cannot assess workflow: {exc.code}")
    except ReviewInputError as exc:
        _fail(json_output=json_output, message=f"cannot assess workflow: {exc}")
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_workflow(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@student_app.command("workspace")
def student_workspace(
    current: Annotated[Path, typer.Argument(help="Explicit saved snapshot JSON file.")],
    board: Annotated[
        Path | None, typer.Option("--board", help="Explicit personal board JSON file.")
    ] = None,
    previous: Annotated[
        Path | None, typer.Option("--previous", help="Earlier saved snapshot.")
    ] = None,
    course_limit: int = typer.Option(20, "--course-limit", help="Courses shown (1-100)."),
    action_limit: int = typer.Option(20, "--action-limit", help="Personal actions shown (1-200)."),
    show_grades: bool = typer.Option(
        False, "--show-grades", help="Show one saved grade value per course."
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit student_workspace schema v1."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Orient yourself with saved academic evidence and optional manual planning, offline."""
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    if not 1 <= course_limit <= 100 or not 1 <= action_limit <= 200:
        _usage_error("limits must be within the documented ranges")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        current_doc = load_snapshot_document(current)
        previous_doc = load_snapshot_document(previous) if previous is not None else None
        board_doc = load_board(board)[0] if board is not None else None
        payload = workspace_json(
            current_doc,
            board=board_doc,
            previous=previous_doc,
            course_limit=course_limit,
            action_limit=action_limit,
            show_grades=show_grades,
        )
    except (CompareInputError, BoardError, ReviewInputError) as exc:
        _fail(json_output=json_output, message=f"cannot open workspace ({exc})", hint_code=str(exc))
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_workspace(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@student_app.command("situation")
def student_situation(
    current: Annotated[Path, typer.Argument(help="Explicit saved snapshot JSON file.")],
    previous: Annotated[
        Path | None, typer.Option("--previous", help="Earlier saved snapshot for observed changes.")
    ] = None,
    course: Annotated[
        list[str] | None, typer.Option("--course", help="Exact numeric course id (repeatable).")
    ] = None,
    due_from: Annotated[
        str | None,
        typer.Option("--due-from", help="First displayed due calendar date, YYYY-MM-DD."),
    ] = None,
    due_to: Annotated[
        str | None,
        typer.Option("--due-to", help="Last displayed due calendar date, YYYY-MM-DD."),
    ] = None,
    due_kind: str = typer.Option(
        "any", "--due-kind", help="Select any, recognized or unrecognized displayed dates."
    ),
    limit: int = typer.Option(
        SITUATION_DEFAULT_ITEMS,
        "--limit",
        help=f"Items shown per academic source and change events (1-{SITUATION_MAX_ITEMS}).",
    ),
    show_grades: bool = typer.Option(
        False, "--show-grades", help="Include saved displayed grade and points strings."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit student_academic_situation schema v1."
    ),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Compose grounded academic observations from explicit saved files, offline."""
    ids = tuple(course or ())
    if len(ids) > 20 or len(set(ids)) != len(ids) or any(not is_numeric_id(c) for c in ids):
        _usage_error("--course must be a numeric id (each at most once, at most 20)")
    if not 1 <= limit <= SITUATION_MAX_ITEMS:
        _usage_error(f"--limit must be between 1 and {SITUATION_MAX_ITEMS}")
    if due_kind not in {"any", "recognized", "unrecognized"}:
        _usage_error("--due-kind must be any, recognized or unrecognized")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        current_doc = load_snapshot_document(current)
        previous_doc = load_snapshot_document(previous) if previous is not None else None
        payload = situation_json(
            current_doc,
            previous=previous_doc,
            course_ids=ids,
            due_from=due_from,
            due_to=due_to,
            due_kind=due_kind,
            limit=limit,
            show_grades=show_grades,
        )
    except CompareInputError as exc:
        _fail(
            json_output=json_output,
            message=f"cannot assess situation: {exc.code}",
            hint_code=exc.code,
        )
    except ReviewInputError as exc:
        _fail(
            json_output=json_output,
            message=f"cannot assess situation: {exc}",
            hint_code=str(exc),
        )
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_situation(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@student_app.command("search")
def student_search(
    current: Annotated[Path, typer.Argument(help="Explicit saved snapshot JSON file.")],
    query: Annotated[
        str, typer.Option("--query", help="Course name/code/id or assignment title/id.")
    ],
    kind: str = typer.Option("all", "--kind", help="Search all, course or assignment."),
    match: str = typer.Option("contains", "--match", help="Normalized exact or contains matching."),
    course: Annotated[str | None, typer.Option("--course", help="Exact saved course id.")] = None,
    limit: int = typer.Option(
        ENTITY_DEFAULT_PAGE, "--limit", help=f"Results per page (1-{ENTITY_MAX_PAGE})."
    ),
    offset: int = typer.Option(
        0, "--offset", help=f"Zero-based result offset (0-{ENTITY_MAX_OFFSET})."
    ),
    json_output: bool = typer.Option(
        False, "--json", help="Emit student_academic_entity_search schema v1."
    ),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Search all observed course and assignment records in one saved file, offline."""
    if kind not in {"all", "course", "assignment"} or match not in {"exact", "contains"}:
        _usage_error("--kind must be all, course or assignment; --match exact or contains")
    if not 1 <= limit <= ENTITY_MAX_PAGE or not 0 <= offset <= ENTITY_MAX_OFFSET:
        _usage_error("--limit or --offset is out of range")
    if course is not None and (not is_numeric_id(course) or len(course) > 32):
        _usage_error("--course must be an exact numeric saved id")
    try:
        validate_search_text(query)
    except ValueError:
        _usage_error("--query must be 1-100 printable characters")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        payload = entity_search_json(
            load_snapshot_document(current),
            query=query,
            kind=kind,
            strategy=match,
            course_id=course,
            limit=limit,
            offset=offset,
        )
    except (CompareInputError, ReviewInputError) as exc:
        code = exc.code if isinstance(exc, CompareInputError) else str(exc)
        _fail(json_output=json_output, message=f"cannot search snapshot: {code}", hint_code=code)
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_entities(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@student_app.command("lookup")
def student_lookup(
    current: Annotated[Path, typer.Argument(help="Explicit saved snapshot JSON file.")],
    course: Annotated[str, typer.Option("--course", help="Exact saved course id.")],
    assignment: Annotated[
        str, typer.Option("--assignment", help="Exact course-scoped assignment id.")
    ],
    previous: Annotated[
        Path | None,
        typer.Option("--previous", help="Earlier saved snapshot for value-free comparison."),
    ] = None,
    json_output: bool = typer.Option(
        False, "--json", help="Emit student_academic_assignment_lookup schema v1."
    ),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Retrieve one exact observed assignment without a provider request."""
    if (
        not is_numeric_id(course)
        or len(course) > 32
        or not is_numeric_id(assignment)
        or len(assignment) > 32
    ):
        _usage_error("--course and --assignment must be exact numeric saved ids")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        current_doc = load_snapshot_document(current)
        previous_doc = load_snapshot_document(previous) if previous is not None else None
        payload = lookup_json(
            current_doc, course_id=course, assignment_id=assignment, previous=previous_doc
        )
    except (CompareInputError, ReviewInputError) as exc:
        code = exc.code if isinstance(exc, CompareInputError) else str(exc)
        _fail(json_output=json_output, message=f"cannot look up assignment: {code}", hint_code=code)
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_entities(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@app.command("guide")
def student_guide(
    topic: str = typer.Argument("getting-started", help="Guide topic; see bare guide for topics."),
    json_output: bool = typer.Option(
        False, "--json", help="Emit student_guided_workflow schema v1."
    ),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Print inert command sequences; running login or snapshot capture uses Brightspace."""
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        payload = guide_json(topic)
    except ValueError:
        _usage_error("unknown guide topic")
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_guide(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


def _study_destination(output: Path, input_path: Path | None = None) -> Path:
    if input_path is not None:
        try:
            if output.resolve() == input_path.resolve() or (
                output.exists() and input_path.exists() and output.samefile(input_path)
            ):
                _usage_error("--output must be a new file, distinct from the input")
        except (OSError, RuntimeError):
            _usage_error("--output path cannot be resolved")
    destination = _preflight_output(output, "json")
    assert destination is not None
    return destination


def _write_board(board: dict[str, Any], destination: Path) -> None:
    try:
        data = encode_board(board)
        publish_report(destination, data)
    except (BoardError, ExportError) as exc:
        _fail(json_output=False, message=f"study board was not written ({exc.code})")
    typer.echo(
        f"Created board {board['board_id']} revision {board['revision']} "
        f"with {len(board['actions'])} actions",
        err=True,
    )
    typer.echo("Personal planning state only; provider submission status is unchanged.", err=True)
    if any(read["status"] != "success" for read in board["source"]["assignment_reads"]):
        typer.echo("warning: some assignment reads failed or were not requested.", err=True)


@study_app.command("create")
def study_create(
    snapshot: Annotated[Path, typer.Argument(help="Explicit saved snapshot JSON file.")],
    output: Annotated[
        Path, typer.Option("--output", help="New board JSON file; never overwritten.")
    ],
    no_import_assignments: bool = typer.Option(
        False, "--no-import-assignments", help="Start with no assignment actions."
    ),
    assignment: Annotated[
        list[str] | None,
        typer.Option(
            "--assignment",
            help="Import COURSE_ID:ASSIGNMENT_ID (repeatable). Default: all observed.",
        ),
    ] = None,
) -> None:
    """Create an offline personal board from one saved snapshot."""
    if no_import_assignments and assignment:
        _usage_error("--assignment cannot be combined with --no-import-assignments")
    if assignment is not None and len(assignment) > 1000:
        _usage_error("--assignment accepts at most 1000 references")
    selected: list[tuple[str, str]] = []
    for token in assignment or ():
        parts = token.split(":")
        if len(parts) != 2 or any(
            not part or len(part) > 100 or not part.isascii() or not part.isdecimal()
            for part in parts
        ):
            _usage_error("--assignment must be COURSE_ID:ASSIGNMENT_ID (numeric IDs)")
        selected.append((parts[0], parts[1]))
    if len(set(selected)) != len(selected):
        _usage_error("--assignment references must be unique")
    destination = _study_destination(output, snapshot)
    try:
        board = create_board(
            load_snapshot_document(snapshot),
            import_assignments=not no_import_assignments,
            selected_assignments=tuple(selected) if assignment is not None else None,
        )
    except (CompareInputError, BoardError) as exc:
        _fail(json_output=False, message=f"cannot create board ({exc.code})")
    _write_board(board, destination)


@study_app.command("add")
def study_add(
    board_path: Annotated[Path, typer.Argument(help="Existing board revision JSON file.")],
    title: Annotated[str, typer.Argument(help="Short personal action title.")],
    output: Annotated[Path, typer.Option("--output", help="New board revision JSON file.")],
    priority: str = typer.Option(
        "normal", "--priority", help="Manual priority: low, normal, high."
    ),
    note: Annotated[
        str | None, typer.Option("--note", help="Short personal note (max 500 characters).")
    ] = None,
    target_date: Annotated[
        str | None, typer.Option("--target-date", help="Personal target date, YYYY-MM-DD.")
    ] = None,
) -> None:
    """Add a personal action in a new immutable board revision."""
    destination = _study_destination(output, board_path)
    try:
        board, digest = load_board(board_path)
        revised = add_action(
            board, digest, title, priority=priority, note=note, target_date=target_date
        )
    except BoardError as exc:
        _fail(json_output=False, message=f"cannot add action ({exc})")
    _write_board(revised, destination)
    typer.echo(f"New action ID: {revised['actions'][-1]['id']}", err=True)


@study_app.command("update")
def study_update(
    board_path: Annotated[Path, typer.Argument(help="Existing board revision JSON file.")],
    task: Annotated[str, typer.Option("--task", help="Exact action ID shown by study show.")],
    output: Annotated[Path, typer.Option("--output", help="New board revision JSON file.")],
    state: Annotated[
        str | None, typer.Option("--state", help="todo, in_progress, done, deferred.")
    ] = None,
    priority: Annotated[str | None, typer.Option("--priority", help="low, normal, high.")] = None,
    note: Annotated[
        str | None, typer.Option("--note", help="Set or replace a short personal note.")
    ] = None,
    clear_note: bool = typer.Option(False, "--clear-note", help="Clear the personal note."),
    target_date: Annotated[
        str | None, typer.Option("--target-date", help="Personal target date, YYYY-MM-DD.")
    ] = None,
    clear_target_date: bool = typer.Option(
        False, "--clear-target-date", help="Clear the personal target date."
    ),
) -> None:
    """Change manual planning fields in a new immutable revision."""
    destination = _study_destination(output, board_path)
    try:
        board, digest = load_board(board_path)
        revised = update_action(
            board,
            digest,
            task,
            state=state,
            priority=priority,
            note=note,
            clear_note=clear_note,
            target_date=target_date,
            clear_target_date=clear_target_date,
        )
    except BoardError as exc:
        _fail(json_output=False, message=f"cannot update action ({exc})")
    _write_board(revised, destination)


@study_app.command("show")
def study_show(
    board_path: Annotated[Path, typer.Argument(help="Saved personal board revision JSON file.")],
    state: Annotated[str | None, typer.Option("--state", help="Filter manual state.")] = None,
    priority: Annotated[
        str | None, typer.Option("--priority", help="Filter manual priority.")
    ] = None,
    course_id: Annotated[
        str | None, typer.Option("--course-id", help="Filter exact course ID.")
    ] = None,
    kind: Annotated[str | None, typer.Option("--kind", help="assignment or personal.")] = None,
    limit: int = typer.Option(50, "--limit", help="Maximum actions shown (1-200)."),
    hide_notes: bool = typer.Option(False, "--hide-notes", help="Omit personal notes from report."),
    json_output: bool = typer.Option(False, "--json", help="Versioned JSON board report."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Show a bounded board report offline; notes are visible unless --hide-notes."""
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        board, _ = load_board(board_path)
        payload = board_report(
            board,
            state=state,
            priority=priority,
            course_id=course_id,
            kind=kind,
            limit=limit,
            include_notes=not hide_notes,
        )
    except BoardError as exc:
        _fail(json_output=json_output, message=f"cannot show board ({exc})")
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_study_report(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@study_app.command("plan")
def study_plan(
    board_path: Annotated[Path, typer.Argument(help="Explicit saved board revision JSON file.")],
    state: Annotated[str | None, typer.Option("--state", help="Filter manual state.")] = None,
    priority: Annotated[
        str | None, typer.Option("--priority", help="Filter manual priority.")
    ] = None,
    course_id: Annotated[
        str | None, typer.Option("--course-id", help="Filter exact course ID.")
    ] = None,
    kind: Annotated[str | None, typer.Option("--kind", help="assignment or personal.")] = None,
    target_from: Annotated[
        str | None, typer.Option("--target-from", help="Inclusive personal date YYYY-MM-DD.")
    ] = None,
    target_to: Annotated[
        str | None, typer.Option("--target-to", help="Inclusive personal date YYYY-MM-DD.")
    ] = None,
    limit: int = typer.Option(50, "--limit", help="Maximum actions shown (1-200)."),
    show_notes: bool = typer.Option(
        False, "--show-notes", help="Opt in to personal note contents."
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit student_study_plan schema v1."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """View manually tracked progress, priorities and personal target dates, offline."""
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    if not 1 <= limit <= 200:
        _usage_error("--limit must be between 1 and 200")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        board, _ = load_board(board_path)
        payload = plan_json(
            board,
            state=state,
            priority=priority,
            course_id=course_id,
            kind=kind,
            target_from=target_from,
            target_to=target_to,
            limit=limit,
            show_notes=show_notes,
        )
    except BoardError as exc:
        _fail(
            json_output=json_output, message=f"cannot plan board ({exc.code})", hint_code=exc.code
        )
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_plan(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@study_app.command("reconcile")
def study_reconcile(
    board_path: Annotated[Path, typer.Argument(help="Saved personal board revision JSON file.")],
    snapshot: Annotated[Path, typer.Argument(help="Newer saved snapshot JSON file.")],
    limit: int = typer.Option(100, "--limit", help="Maximum assignment references shown (1-200)."),
    json_output: bool = typer.Option(False, "--json", help="Versioned JSON reconciliation report."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Compare saved assignment evidence without changing the board."""
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    destination = _preflight_output(output, "json" if json_output else output_format)
    try:
        board, _ = load_board(board_path)
        payload = reconcile(board, load_snapshot_document(snapshot), limit=limit)
    except (BoardError, CompareInputError) as exc:
        _fail(json_output=json_output, message=f"cannot reconcile board ({exc.code})")
    _emit_report(
        json.dumps(payload) + "\n"
        if json_output
        else render_study_report(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


def _study_report_options(
    output_format: str, json_output: bool, output: Path | None
) -> Path | None:
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    return _preflight_output(output, "json" if json_output else output_format)


def _emit_study_revision_report(
    payload: dict[str, Any], *, json_output: bool, output_format: str, destination: Path | None
) -> None:
    _emit_report(
        study_json_report(payload)
        if json_output
        else render_study_revision_report(payload, markdown=output_format == "markdown"),
        destination=destination,
    )


@study_app.command("history")
def study_history(
    boards: Annotated[
        list[Path],
        typer.Argument(help="Explicit board revision files (1-20); no directory search."),
    ],
    summary: bool = typer.Option(
        False, "--summary", help="Show first and latest supplied entries only."
    ),
    json_output: bool = typer.Option(False, "--json", help="Versioned JSON history report."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Inspect named immutable revisions and verify supplied adjacent links."""
    destination = _study_report_options(output_format, json_output, output)
    try:
        payload = study_history_report(boards, summary=summary)
    except BoardError as exc:
        _fail(
            json_output=json_output,
            message=f"cannot inspect history ({exc.code})",
            hint_code=exc.code,
        )
    _emit_study_revision_report(
        payload, json_output=json_output, output_format=output_format, destination=destination
    )


@study_app.command("compare")
def study_compare(
    older_path: Annotated[Path, typer.Argument(help="Older board revision JSON file.")],
    newer_path: Annotated[Path, typer.Argument(help="Newer board revision JSON file.")],
    limit: int = typer.Option(100, "--limit", help="Maximum changes shown (1-200)."),
    json_output: bool = typer.Option(False, "--json", help="Versioned JSON comparison."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Compare personal changes by action ID without revealing note values."""
    destination = _study_report_options(output_format, json_output, output)
    try:
        older, old_hash = load_board(older_path)
        newer, _ = load_board(newer_path)
        payload = compare_study_boards(older, old_hash, newer, limit=limit)
    except BoardError as exc:
        _fail(
            json_output=json_output,
            message=f"cannot compare boards ({exc.code})",
            hint_code=exc.code,
        )
    _emit_study_revision_report(
        payload, json_output=json_output, output_format=output_format, destination=destination
    )


@study_app.command("batch")
def study_batch(
    board_path: Annotated[Path, typer.Argument(help="Current board revision JSON file.")],
    changes_path: Annotated[Path, typer.Argument(help="Explicit versioned changes JSON file.")],
    output: Annotated[
        Path, typer.Option("--output", help="New immutable board revision JSON file.")
    ],
) -> None:
    """Apply ordered manual changes in one new revision, all or nothing."""
    destination = _study_destination(output, board_path)
    if destination == changes_path.resolve():
        _usage_error("--output must differ from the changes file")
    try:
        board, digest = load_board(board_path)
        changes = load_changes(changes_path)
        revised, created = batch_study_changes(board, digest, changes)
    except BoardError as exc:
        _fail(json_output=False, message=f"cannot apply study changes ({exc.code})")
    _write_board(revised, destination)
    for item in created:
        typer.echo(f"{item['op_id']}: new action ID {item['action_id']}", err=True)


@study_app.command("find")
def study_find(
    board_path: Annotated[Path, typer.Argument(help="Saved board revision JSON file.")],
    query: str = typer.Option(
        ..., "--query", help="Local title, ID, course, state, priority or target date text."
    ),
    state: Annotated[str | None, typer.Option("--state", help="Filter manual state.")] = None,
    priority: Annotated[
        str | None, typer.Option("--priority", help="Filter manual priority.")
    ] = None,
    course_id: Annotated[
        str | None, typer.Option("--course-id", help="Filter exact course ID.")
    ] = None,
    kind: Annotated[str | None, typer.Option("--kind", help="personal or assignment.")] = None,
    limit: int = typer.Option(50, "--limit", help="Maximum actions shown (1-200)."),
    json_output: bool = typer.Option(False, "--json", help="Versioned JSON search report."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Find exact action IDs locally; personal notes are never searched."""
    destination = _study_report_options(output_format, json_output, output)
    try:
        board, _ = load_board(board_path)
        payload = find_study_actions(
            board,
            query,
            state=state,
            priority=priority,
            course_id=course_id,
            kind=kind,
            limit=limit,
        )
    except BoardError as exc:
        _fail(json_output=json_output, message=f"cannot find study action ({exc.code})")
    _emit_study_revision_report(
        payload, json_output=json_output, output_format=output_format, destination=destination
    )


@study_app.command("restore")
def study_restore(
    current_path: Annotated[
        Path, typer.Argument(help="Current board revision JSON file; becomes direct parent.")
    ],
    earlier_path: Annotated[
        Path, typer.Argument(help="Earlier board revision whose personal plan is restored.")
    ],
    output: Annotated[
        Path, typer.Option("--output", help="New immutable board revision JSON file.")
    ],
) -> None:
    """Restore earlier manual fields while retaining later actions and current provider evidence."""
    destination = _study_destination(output, current_path)
    try:
        current, current_hash = load_board(current_path)
        earlier, earlier_hash = load_board(earlier_path)
        revised, payload = restore_study_board(current, current_hash, earlier, earlier_hash)
    except BoardError as exc:
        _fail(
            json_output=False,
            message=f"cannot restore study plan ({exc.code})",
            hint_code=exc.code,
        )
    _write_board(revised, destination)
    typer.echo(render_study_revision_report(payload), err=True)


@academic_app.command("search")
def academic_search(
    query: str = typer.Option(
        ..., "--query", help="Case-insensitive text to find (local, 1-100 printable characters)."
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit the versioned JSON envelope."),
    output_format: str = typer.Option("text", "--format", help="Human report: text or markdown."),
    course: Annotated[
        list[str] | None,
        typer.Option("--course", help="Course id, code, or name (repeatable)."),
    ] = None,
    max_courses: int = typer.Option(10, "--max-courses", help="Maximum selected courses (1-20)."),
    all_courses: bool = typer.Option(False, "--all-courses", help="Include inactive courses."),
    source: Annotated[
        list[str] | None,
        typer.Option(
            "--source",
            help="assignments, grades, announcements or content (repeatable). "
            "Default: assignments, grades and announcements; content is opt-in "
            "(one extra table-of-contents read per selected course).",
        ),
    ] = None,
    limit: int = typer.Option(
        SEARCH_DEFAULT_LIMIT, "--limit", help=f"Maximum matches shown (1-{SEARCH_MAX_LIMIT})."
    ),
    group_by: Annotated[
        str | None,
        typer.Option(
            "--group-by",
            help="course or source: add per-group counts (JSON) / group the report by source.",
        ),
    ] = None,
    title_only: bool = typer.Option(
        False, "--title-only", help="Do not match announcement bodies; match titles only."
    ),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Find a title across assignments, grades, announcements and (opt-in) course content.

    Local matching over records the existing readers return; no detail pages, feedback,
    attachments or URLs are fetched. No match does not prove an item does not exist.
    """
    chosen = tuple(source or ())
    if len(set(chosen)) != len(chosen) or any(x not in SEARCH_SOURCES for x in chosen):
        _usage_error(
            "--source must be assignments, grades, announcements or content (each at most once)"
        )
    if not 1 <= limit <= SEARCH_MAX_LIMIT:
        _usage_error(f"--limit must be between 1 and {SEARCH_MAX_LIMIT}")
    if group_by not in (None, "course", "source"):
        _usage_error("--group-by must be course or source")
    try:
        folded = validate_search_text(query)
    except ValueError:
        _usage_error("--query must be 1-100 printable characters")
    if output_format not in {"text", "markdown"} or (json_output and output_format != "text"):
        _usage_error("--format accepts text or markdown and cannot be combined with --json")
    if not 1 <= max_courses <= 20:
        _usage_error("--max-courses must be between 1 and 20")
    if len(course or []) > 20:
        _usage_error("at most 20 --course values are allowed")
    try:
        queries = tuple(validate_course_query(q) for q in (course or []))
    except CourseResolutionError:
        _usage_error("--course value is invalid")
    destination = _preflight_output(output, "json" if json_output else output_format)
    sources = tuple(x for x in SEARCH_SOURCES if x in chosen) or DEFAULT_SEARCH_SOURCES
    config = _load_cli_config()
    try:
        headers = _build_auth_service(config).header_provider()
        outcome = run_search(
            snapshots=_build_snapshot_service(config, headers),
            content=_build_content_service(config, headers) if "content" in sources else None,
            query=folded,
            sources=sources,
            default_sources=not chosen,
            active_only=not all_courses,
            max_courses=max_courses,
            course_queries=queries,
            title_only=title_only,
        )
    except CourseResolutionError as exc:
        _fail(json_output=json_output, message=course_error_message(exc, _terminal_text))
    except D2LError as exc:
        _fail(json_output=json_output, message=str(exc))
    except CourseLimitExceededError as exc:
        _fail(json_output=json_output, message=course_limit_message(exc.selected, exc.limit))
    except ValueError:
        _fail(json_output=json_output, message="course selection or normalized data is invalid")

    if destination is not None and search_is_total_failure(outcome):
        _fail(json_output=json_output, message="no report written: every requested read failed")
    payload = search_json(outcome, limit=limit, group_by=group_by)
    if json_output:
        _emit_report(json.dumps(payload) + "\n", destination=destination)
    else:
        _emit_report(
            render_search(payload, markdown=output_format == "markdown"), destination=destination
        )
    if search_is_partial(outcome):
        typer.echo("warning: some reads failed; inspect per-course source status", err=True)
    if search_is_total_failure(outcome):
        raise typer.Exit(code=1)


def _emit_evidence_payload(payload: dict[str, Any], output: Path | None) -> None:
    destination = _preflight_output(output, "json")
    _emit_report(json.dumps(payload, ensure_ascii=True) + "\n", destination=destination)


@evidence_app.command("validate")
def evidence_validate(
    current: Annotated[Path, typer.Argument(help="Explicit projected evidence JSON file.")],
    json_output: bool = typer.Option(False, "--json", help="Emit a versioned JSON envelope."),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Validate an explicit projected evidence document without provider access."""
    try:
        doc = load_projected_evidence(current)
    except ProjectedEvidenceError as exc:
        _fail(json_output=json_output, message=f"cannot validate evidence: {exc.code}")
    _emit_evidence_payload(
        {
            "kind": "projected_academic_validation",
            "schema_version": 1,
            "valid": True,
            "offline": True,
            "origin_verified": False,
            "evidence_profile": doc["evidence_profile"],
            "requested_course_count": len(doc["acquisition"]["requested_course_ids"]),
            "observed_course_count": len(doc["courses"]),
            "requested_course_ids": sorted(doc["acquisition"]["requested_course_ids"]),
            "observed_course_ids": sorted(doc["acquisition"]["observed_course_ids"]),
            "missing_requested_course_ids": sorted(
                set(doc["acquisition"]["requested_course_ids"])
                - set(doc["acquisition"]["observed_course_ids"])
            ),
            "observed_record_count": sum(
                len(entry[source])
                for entry in doc["courses"]
                for source in ("assignments", "grades", "announcements")
            ),
        },
        output,
    )


@evidence_app.command("situation")
def evidence_situation(
    current: Annotated[Path, typer.Argument(help="Explicit projected evidence JSON file.")],
    course: Annotated[
        list[str] | None, typer.Option("--course", help="Exact course id; repeatable.")
    ] = None,
    due_from: Annotated[str | None, typer.Option("--due-from")] = None,
    due_to: Annotated[str | None, typer.Option("--due-to")] = None,
    due_kind: str = typer.Option("any", "--due-kind"),
    limit: int = typer.Option(20, "--limit", help="Items per source (1-100)."),
    show_grades: bool = typer.Option(False, "--show-grades"),
    json_output: bool = typer.Option(False, "--json"),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Summarize saved observations and availability, without completion inference."""
    try:
        payload = situation_projected(
            load_projected_evidence(current),
            course_ids=tuple(course or ()),
            due_from=due_from,
            due_to=due_to,
            due_kind=due_kind,
            limit=limit,
            show_grades=show_grades,
        )
    except ProjectedEvidenceError as exc:
        _fail(json_output=json_output, message=f"cannot assess evidence: {exc.code}")
    _emit_evidence_payload(payload, output)


@evidence_app.command("search")
def evidence_search(
    current: Annotated[Path, typer.Argument(help="Explicit projected evidence JSON file.")],
    query: Annotated[str, typer.Option("--query", help="Course or assignment text or exact id.")],
    kind: str = typer.Option("all", "--kind", help="all, course or assignment."),
    match: str = typer.Option("contains", "--match", help="contains or exact."),
    course: Annotated[str | None, typer.Option("--course", help="Exact course id.")] = None,
    limit: int = typer.Option(20, "--limit", help="Page size (1-100)."),
    offset: int = typer.Option(0, "--offset", help="Zero-based offset."),
    show_grades: bool = typer.Option(False, "--show-grades"),
    json_output: bool = typer.Option(False, "--json"),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Search all saved course and assignment records before paging."""
    try:
        payload = search_projected(
            load_projected_evidence(current),
            query=query,
            kind=kind,
            strategy=match,
            course_id=course,
            limit=limit,
            offset=offset,
            show_grades=show_grades,
        )
    except ProjectedEvidenceError as exc:
        _fail(json_output=json_output, message=f"cannot search evidence: {exc.code}")
    _emit_evidence_payload(payload, output)


@evidence_app.command("lookup")
def evidence_lookup(
    current: Annotated[Path, typer.Argument(help="Explicit projected evidence JSON file.")],
    course: Annotated[str, typer.Option("--course", help="Exact course id.")],
    assignment: Annotated[str, typer.Option("--assignment", help="Exact assignment id.")],
    show_grades: bool = typer.Option(False, "--show-grades"),
    json_output: bool = typer.Option(False, "--json"),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Retrieve one unique observed assignment within a saved course."""
    try:
        payload = lookup_projected(
            load_projected_evidence(current),
            course_id=course,
            assignment_id=assignment,
            show_grades=show_grades,
        )
    except ProjectedEvidenceError as exc:
        _fail(json_output=json_output, message=f"cannot look up evidence: {exc.code}")
    _emit_evidence_payload(payload, output)


@evidence_app.command("compare")
def evidence_compare(
    previous: Annotated[Path, typer.Argument(help="Earlier projected evidence file.")],
    current: Annotated[Path, typer.Argument(help="Later projected evidence file.")],
    limit: int = typer.Option(100, "--limit", help="Maximum events and uncertainty rows (1-200)."),
    json_output: bool = typer.Option(False, "--json"),
    output: Annotated[Path | None, typer.Option("--output", help=_OUTPUT_HELP)] = None,
) -> None:
    """Compare observed assignment fields without exposing provider values."""
    try:
        payload = compare_projected(
            load_projected_evidence(previous), load_projected_evidence(current), limit=limit
        )
    except ProjectedEvidenceError as exc:
        _fail(json_output=json_output, message=f"cannot compare evidence: {exc.code}")
    _emit_evidence_payload(payload, output)


def main() -> None:
    harden_output_streams()
    app()


if __name__ == "__main__":
    main()
