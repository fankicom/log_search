"""Log parsing and formatting helpers for HA Log Search."""

from __future__ import annotations

from datetime import datetime
import html
import re
from typing import Any

ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")

LEVEL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CRITICAL", re.compile(r"\b(?:EMERGENCY|EMERG|ALERT|CRITICAL|CRIT|FATAL)\b", re.I)),
    ("ERROR", re.compile(r"\b(?:ERROR|ERR)\b", re.I)),
    ("WARNING", re.compile(r"\b(?:WARNING|WARN)\b", re.I)),
    ("NOTICE", re.compile(r"\bNOTICE\b", re.I)),
    ("INFO", re.compile(r"\bINFO\b", re.I)),
    ("DEBUG", re.compile(r"\b(?:DEBUG|TRACE)\b", re.I)),
)

TIMESTAMP_RE = re.compile(
    r"(?P<date>\d{4}-\d{2}-\d{2})[T ]"
    r"(?P<time>\d{2}:\d{2}:\d{2})"
    r"(?P<fraction>[.,]\d+)?"
    r"(?P<tz>Z|[+-]\d{2}:\d{2})?"
)

LEVEL_COLORS: dict[str, str] = {
    "CRITICAL": "var(--error-color, #db4437)",
    "ERROR": "var(--error-color, #db4437)",
    "WARNING": "var(--warning-color, #ffa600)",
    "NOTICE": "var(--accent-color, #03a9f4)",
    "INFO": "var(--primary-text-color)",
    "DEBUG": "var(--secondary-text-color)",
    "": "var(--primary-text-color)",
}

BORDER_COLORS: dict[str, str] = {
    "CRITICAL": "var(--error-color, #db4437)",
    "ERROR": "var(--error-color, #db4437)",
    "WARNING": "var(--warning-color, #ffa600)",
    "NOTICE": "var(--accent-color, #03a9f4)",
    "INFO": "var(--info-color, #2196f3)",
    "DEBUG": "var(--secondary-text-color)",
    "": "transparent",
}


def strip_ansi(value: str) -> str:
    return ANSI_RE.sub("", value)


def detect_level(line: str) -> str:
    for level, pattern in LEVEL_PATTERNS:
        if pattern.search(line):
            return level
    return ""


def parse_timestamp(line: str) -> tuple[str, float | None]:
    matches = list(TIMESTAMP_RE.finditer(line))

    if not matches:
        return "", None

    match = matches[-1]
    display = f"{match.group('date')} {match.group('time')}"

    iso = (
        f"{match.group('date')}T{match.group('time')}"
        f"{(match.group('fraction') or '').replace(',', '.')}"
        f"{match.group('tz') or ''}"
    )

    if iso.endswith("Z"):
        iso = f"{iso[:-1]}+00:00"

    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return display, None

    try:
        return display, dt.timestamp()
    except (OSError, OverflowError, ValueError):
        return display, None


def make_result(source: str, line: str) -> dict[str, Any]:
    timestamp, sort_ts = parse_timestamp(line)

    return {
        "timestamp": timestamp,
        "source": source,
        "level": detect_level(line),
        "text": line,
        "_sort_ts": sort_ts,
    }


def _highlight_text(
    text: str,
    patterns: list[re.Pattern[str]],
) -> str:
    if not patterns:
        return html.escape(text)

    matches: list[tuple[int, int]] = []

    for pattern in patterns:
        for match in pattern.finditer(text):
            start, end = match.span()
            if start != end:
                matches.append((start, end))

    if not matches:
        return html.escape(text)

    matches.sort()
    merged: list[tuple[int, int]] = []

    for start, end in matches:
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            prev_start, prev_end = merged[-1]
            merged[-1] = (prev_start, max(prev_end, end))

    parts: list[str] = []
    last = 0

    for start, end in merged:
        if start > last:
            parts.append(html.escape(text[last:start]))

        parts.append(
            "<mark>"
            f"{html.escape(text[start:end])}"
            "</mark>"
        )
        last = end

    if last < len(text):
        parts.append(html.escape(text[last:]))

    return "".join(parts)


def build_html(
    results: list[dict[str, Any]],
    highlight_patterns: list[re.Pattern[str]],
) -> str:
    if not results:
        return (
            "<div style=\"padding:12px;color:var(--secondary-text-color);"
            "font-style:italic;\">Keine Treffer</div>"
        )

    rows: list[str] = []

    for item in results:
        timestamp = html.escape(str(item.get("timestamp") or ""))
        source = html.escape(str(item.get("source") or ""))
        level = html.escape(str(item.get("level") or ""))
        text = str(item.get("text") or "")

        level_key = str(item.get("level") or "")
        color = LEVEL_COLORS.get(level_key, LEVEL_COLORS[""])
        border = BORDER_COLORS.get(level_key, BORDER_COLORS[""])

        highlighted_text = _highlight_text(text, highlight_patterns)

        rows.append(
            "<div style=\""
            "display:grid;"
            "grid-template-columns:150px 160px 90px minmax(0,1fr);"
            "gap:8px;"
            "align-items:start;"
            "padding:2px 6px;"
            f"border-left:4px solid {border};"
            f"color:{color};"
            "font-family:Consolas,'Cascadia Mono','Courier New',monospace;"
            "font-size:14px;"
            "line-height:1.45;"
            "min-width:850px;"
            "\">"
            f"<div style=\"white-space:nowrap;opacity:.75;\">{timestamp}</div>"
            f"<div style=\"white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600;\">{source}</div>"
            f"<div style=\"white-space:nowrap;font-weight:700;\">{level}</div>"
            f"<div style=\"white-space:pre-wrap;overflow-wrap:anywhere;min-width:0;\">{highlighted_text}</div>"
            "</div>"
        )

    return (
        "<div style=\"width:100%;overflow:auto;box-sizing:border-box;\">"
        + "".join(rows)
        + "</div>"
    )


def build_markdown(
    results: list[dict[str, Any]],
    highlight_patterns: list[re.Pattern[str]],
) -> str:
    if not results:
        return "<i>Keine Treffer</i>"

    rows: list[str] = []

    for item in results:
        timestamp = html.escape(str(item.get("timestamp") or ""))
        source = html.escape(str(item.get("source") or ""))
        level = html.escape(str(item.get("level") or ""))

        text = (
            str(item.get("text") or "")
            .replace("\r", " ")
            .replace("\n", " ")
        )

        text = _highlight_text(text, highlight_patterns)

        rows.append(
            "<tr>"
            f"<td>{timestamp}</td>"
            f"<td>{source}</td>"
            f"<td>{level}</td>"
            f"<td>{text}</td>"
            "</tr>"
        )

    return (
        "<table>"
        "<thead><tr>"
        "<th>Zeit</th><th>Quelle</th><th>Level</th><th>Meldung</th>"
        "</tr></thead>"
        "<tbody>"
        + "".join(rows)
        + "</tbody>"
        "</table>"
    )
