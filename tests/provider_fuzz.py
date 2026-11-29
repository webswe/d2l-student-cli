"""Shared mutation fuzzer for the pure provider parsers (fictional payloads only).

The contract under test: whatever shape a provider (or an interposed proxy)
returns, a parser either produces a normalized value or raises a typed
``D2LError``. It must never leak a raw ``TypeError``/``KeyError``/``ValueError``
and must never copy hostile provider text into an exception message.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from typing import Any

from d2l_cli.client.errors import D2LError

SENTINEL = "SENTINEL_PRIVATE_RECORD_42"

MUTATIONS: tuple[Any, ...] = (
    None,
    True,
    False,
    0,
    -1,
    2**70,
    1.5,
    float("inf"),
    float("nan"),
    "",
    " ",
    "x" * 20_000,
    "\x1b[31mred\x1b]0;t\x07",
    "<script>alert(1)</script>",
    "12abc",
    "１２",  # full-width digits
    " 12 ",
    "-5",
    "1e3",
    "0",
    [],
    {},
    [None],
    [{}],
    {"a": 1},
    SENTINEL,
    [SENTINEL],
    {"Text": SENTINEL, "Html": SENTINEL},
)


def _paths(node: Any, prefix: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    yield prefix
    if isinstance(node, dict):
        for key in node:
            yield from _paths(node[key], (*prefix, key))
    elif isinstance(node, list):
        for index in range(min(len(node), 3)):
            yield from _paths(node[index], (*prefix, index))


def _replace(root: Any, path: tuple[Any, ...], value: Any) -> Any:
    if not path:
        return copy.deepcopy(value)
    clone = copy.deepcopy(root)
    cursor = clone
    for step in path[:-1]:
        cursor = cursor[step]
    cursor[path[-1]] = copy.deepcopy(value)
    return clone


def _deleted(root: Any, path: tuple[Any, ...]) -> Any:
    clone = copy.deepcopy(root)
    cursor = clone
    for step in path[:-1]:
        cursor = cursor[step]
    if isinstance(cursor, dict):
        del cursor[path[-1]]
    else:
        cursor.pop(path[-1])
    return clone


def mutants(payload: Any) -> Iterator[tuple[str, Any]]:
    for path in _paths(payload):
        for index, value in enumerate(MUTATIONS):
            yield f"{path!r}<-mutation{index}", _replace(payload, path, value)
        if path:
            yield f"{path!r}<-deleted", _deleted(payload, path)


def violations(parse: Callable[[Any], object], payload: Any) -> list[str]:
    """Return a description of every mutation that breaks the parser contract."""
    problems: list[str] = []
    for label, mutant in mutants(payload):
        try:
            parse(mutant)
        except D2LError as error:
            if SENTINEL in str(error) or "\x1b" in str(error) or "x" * 200 in str(error):
                problems.append(f"{label}: hostile text copied into {type(error).__name__}")
        except Exception as error:  # noqa: BLE001 - this is the point of the harness
            problems.append(f"{label}: {type(error).__name__}")
    return problems
