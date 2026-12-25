"""3-way line merge engine."""

from __future__ import annotations

from typing import Sequence

from kavline.core.diff import diff_opcodes


def intervals_intersect(a_s: int, a_e: int, b_s: int, b_e: int) -> bool:
    """Return True if two change intervals overlap (adjacent changes do not)."""
    if a_s == a_e and b_s == b_e:
        return a_s == b_s
    if a_s == a_e:
        return b_s <= a_s < b_e
    if b_s == b_e:
        return a_s <= b_s < a_e
    return max(a_s, b_s) < min(a_e, b_e)


def three_way_merge(
    base: Sequence[str],
    left: Sequence[str],
    right: Sequence[str],
) -> tuple[list[str], int]:
    """Perform a 3-way merge of base -> left and base -> right.

    Returns (merged_lines, conflict_count).
    """

    def _changes(other: Sequence[str]) -> list[tuple[int, int, list[str]]]:
        return [
            (i1, i2, list(other[j1:j2]))
            for tag, i1, i2, j1, j2 in diff_opcodes(base, other)
            if tag != "equal"
        ]

    events = sorted(
        [(s, e, "L", nl) for s, e, nl in _changes(left)]
        + [(s, e, "R", nl) for s, e, nl in _changes(right)]
    )
    out: list[str] = []
    conflicts = 0
    p = 0
    idx = 0
    while idx < len(events):
        s, e, _side, _nl = events[idx]
        if s > p:
            out.extend(base[p:s])
            p = s
        group = [events[idx]]
        g_end = e
        idx += 1
        while idx < len(events) and any(
            intervals_intersect(events[idx][0], events[idx][1], g[0], g[1]) for g in group
        ):
            group.append(events[idx])
            g_end = max(g_end, events[idx][1])
            idx += 1

        def _side_span(side_key: str) -> list[str]:
            buf: list[str] = []
            cur = s
            for gs, ge, _gside, gnl in sorted(g for g in group if g[2] == side_key):
                if gs > cur:
                    buf.extend(base[cur:gs])
                buf.extend(gnl)
                cur = max(cur, ge)
            if cur < g_end:
                buf.extend(base[cur:g_end])
            return buf

        l_has = any(g[2] == "L" for g in group)
        r_has = any(g[2] == "R" for g in group)
        l_lines = _side_span("L") if l_has else []
        r_lines = _side_span("R") if r_has else []
        if not l_has:
            out.extend(r_lines)
        elif not r_has:
            out.extend(l_lines)
        elif l_lines == r_lines:
            out.extend(l_lines)
        else:
            conflicts += 1
            out.append("<<<<<<< LEFT")
            out.extend(l_lines)
            out.append("=======")
            out.extend(r_lines)
            out.append(">>>>>>> RIGHT")
        p = max(p, g_end)
    out.extend(base[p:])
    return out, conflicts
