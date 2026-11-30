"""Plain-language status notes for ``syllabus find`` (pure; fixed wording only).

Only counts and fixed reason codes are used, never provider text, so the notes
are safe to print on any terminal.
"""

from __future__ import annotations

from d2l_cli.models.syllabus import SyllabusSearch

_REASON_NOTES = {
    "unsupported_file_type": (
        "{n} candidate file(s) are a type this CLI will not download (only PDF, Word .docx "
        "and plain text are supported)."
    ),
    "not_a_file": "{n} candidate(s) are not downloadable files (for example a link or a quiz).",
    "file_version_unsupported": (
        "{n} candidate(s) cannot be fetched because this Brightspace site does not advertise a "
        "supported file API version."
    ),
    "looks_like_an_acknowledgement": (
        "{n} candidate(s) look like an acknowledgement or form rather than the syllabus itself."
    ),
}


def syllabus_find_notes(search: SyllabusSearch) -> list[str]:
    fetchable = sum(c.fetchable for c in search.candidates)
    notes = [
        f"{search.topic_count} visible topic(s) were listed; {len(search.candidates)} "
        f"candidate(s), {fetchable} downloadable."
    ]
    if search.recommended_topic_id is not None:
        notes.append(
            f"topic {search.recommended_topic_id} clearly leads; fetch it explicitly with "
            f"'d2l syllabus fetch --course {search.course_id} --topic "
            f"{search.recommended_topic_id} --json'. Nothing was downloaded."
        )
    elif fetchable:
        notes.append(
            "no single candidate clearly leads; choose one yourself. Nothing was downloaded."
        )
    else:
        notes.append("no downloadable candidate was found. Nothing was downloaded.")
    for code, template in _REASON_NOTES.items():
        count = sum(code in c.reasons for c in search.candidates)
        if count:
            notes.append(template.format(n=count))
    if not search.candidates:
        notes.append(
            "an empty result does not prove the course has no syllabus: the contents listing can "
            "omit restricted or unavailable items, and the syllabus may be posted elsewhere."
        )
    return notes
