"""Line-based diff engine shared by the UI and HTML exporter."""

from __future__ import annotations

import difflib
import re
from typing import Sequence

Opcode = tuple[str, int, int, int, int]
DiffRow = tuple[str, str, str]


def normalize_lines(
    lines: Sequence[str],
    *,
    ignore_ws: bool = False,
    ignore_case: bool = False,
) -> list[str]:
    result = list(lines)
    if ignore_ws:
        result = [re.sub(r"\s+", " ", line).strip() for line in result]
    if ignore_case:
        result = [line.lower() for line in result]
    return result


def diff_opcodes(a: Sequence[str], b: Sequence[str]) -> list[Opcode]:
    """SequenceMatcher opcodes with common prefix/suffix stripped first."""
    n = min(len(a), len(b))
    p = 0
    while p < n and a[p] == b[p]:
        p += 1
    s = 0
    while s < n - p and a[len(a) - 1 - s] == b[len(b) - 1 - s]:
        s += 1
    ops: list[Opcode] = []
    if p:
        ops.append(("equal", 0, p, 0, p))
    mid_a = a[p : len(a) - s]
    mid_b = b[p : len(b) - s]
    if mid_a or mid_b:
        sm = difflib.SequenceMatcher(None, mid_a, mid_b, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            ops.append((tag, i1 + p, i2 + p, j1 + p, j2 + p))
    if s:
        ops.append(("equal", len(a) - s, len(a), len(b) - s, len(b)))
    return ops


def diff_rows(
    left_lines: Sequence[str],
    right_lines: Sequence[str],
    *,
    ignore_ws: bool = False,
    ignore_case: bool = False,
) -> list[DiffRow]:
    """Return aligned (kind, left_text, right_text) rows for reporting/export."""
    left_cmp = normalize_lines(left_lines, ignore_ws=ignore_ws, ignore_case=ignore_case)
    right_cmp = normalize_lines(right_lines, ignore_ws=ignore_ws, ignore_case=ignore_case)
    rows: list[DiffRow] = []
    for tag, i1, i2, j1, j2 in diff_opcodes(left_cmp, right_cmp):
        if tag == "equal":
            for k in range(i2 - i1):
                rows.append(("equal", left_lines[i1 + k], right_lines[j1 + k]))
        elif tag == "delete":
            for k in range(i1, i2):
                rows.append(("del", left_lines[k], ""))
        elif tag == "insert":
            for k in range(j1, j2):
                rows.append(("add", "", right_lines[k]))
        else:
            for k in range(max(i2 - i1, j2 - j1)):
                l_val = left_lines[i1 + k] if i1 + k < i2 else ""
                r_val = right_lines[j1 + k] if j1 + k < j2 else ""
                rows.append(("mod", l_val, r_val))
    return rows
