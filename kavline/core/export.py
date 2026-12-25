"""Standalone HTML diff report builder."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Sequence

from kavline.config import VERSION, MAX_HTML_EXPORT_ROWS
from kavline.core.diff import diff_rows
from kavline.core.fs import atomic_write

def export_html_report(
    left_path: str,
    right_path: str,
    left_lines: Sequence[str],
    right_lines: Sequence[str],
    output_path: str,
    *,
    rtl: bool = False,
    ignore_ws: bool = False,
    ignore_case: bool = False,
    strings: dict[str, Any] | None = None,
) -> tuple[str, bool]:
    """Export comparison to HTML, returning (msg, truncated)."""
    s = strings or {}
    
    rows = diff_rows(
        left_lines, right_lines, ignore_ws=ignore_ws, ignore_case=ignore_case
    )
    
    total_rows = len(rows)
    truncated = total_rows > MAX_HTML_EXPORT_ROWS
    rows_to_render = rows[:MAX_HTML_EXPORT_ROWS]
    
    body = "".join(
        f'<tr class="{c}"><td>{html.escape(l)}</td><td>{html.escape(r)}</td></tr>'
        for c, l, r in rows_to_render
    )
    
    dir_attr = "rtl" if rtl else "ltr"
    trunc_banner = ""
    if truncated:
        note = s.get("html_truncated_note", "Showing the first {limit} of {n} lines").format(
            limit=MAX_HTML_EXPORT_ROWS, n=total_rows
        )
        trunc_banner = f'<p style="color:#9A3412;font-weight:bold">{html.escape(note)}</p>'
        
    html_doc = f"""<html dir="{dir_attr}"><head><meta charset="utf-8"><title>{s.get("html_title", "Kavline Report")}</title><style>body{{font-family:Segoe UI;background:#F8FAFC}} table{{border-collapse:collapse;width:100%}} td,th{{border:1px solid #E5E7EB;padding:4px 8px;vertical-align:top;white-space:pre-wrap;word-break:break-word}} .add td{{background:#DCFCE7}} .del td{{background:#FFE4E6}} .mod td{{background:#FBEAD9}} .equal td{{background:white}}</style></head><body><h2>◆ {s.get("html_title", "Kavline Report")} - {VERSION}</h2><p>{s.get("html_offline", "100% Offline")} | {datetime.now()}</p>{trunc_banner}<table><tr><th>LEFT: {html.escape(left_path)}</th><th>RIGHT: {html.escape(right_path)}</th></tr>{body}</table></body></html>"""
    
    atomic_write(output_path, html_doc)
    
    return output_path, truncated
