"""The installed application version, independent of the distribution's name.

The distribution name on a package index can differ from the import package (``d2l_cli``) and
may change; the version must not depend on it. A distribution is accepted only if it owns this
package's console script, so an unrelated project that happens to use a similar name is never
reported as this application.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, distribution, packages_distributions

_PACKAGE = "d2l_cli"
# Names this application is or was distributed under: the current name first, then the previous one
# (an environment synced before the rename may still carry it). Ownership of the ``d2l_cli``
# console script decides, so an unrelated project that uses ``d2l-cli`` is never reported.
_KNOWN_DISTRIBUTIONS = ("d2l-student-cli", "d2l-cli")
UNKNOWN = "unknown"


def _owns_console_script(dist_entry_points: object) -> bool:
    return any(
        getattr(ep, "group", None) == "console_scripts"
        and str(getattr(ep, "value", "")).split(":", 1)[0].strip() == _PACKAGE
        for ep in dist_entry_points  # type: ignore[attr-defined]
    )


def installed_version() -> str:
    """Version of the installed distribution that provides ``d2l_cli``, else ``"unknown"``."""
    try:
        mapped = list(packages_distributions().get(_PACKAGE, []))
    except Exception:  # noqa: BLE001 - metadata discovery must never break --version
        mapped = []
    for name in (*mapped, *(n for n in _KNOWN_DISTRIBUTIONS if n not in mapped)):
        try:
            dist = distribution(name)
        except PackageNotFoundError:
            continue
        if _owns_console_script(dist.entry_points):
            return dist.version
    return UNKNOWN
