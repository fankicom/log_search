"""Search expression parser for HA Log Search."""

from __future__ import annotations

from dataclasses import dataclass
import re
import shlex
from typing import Any


@dataclass(slots=True)
class SearchGroup:
    include: list[re.Pattern[str]]
    exclude: list[re.Pattern[str]]
    include_display: list[str]
    exclude_display: list[str]


class SearchExpression:
    def __init__(
        self,
        original: str,
        *,
        regex_mode: bool,
        raw_regex: re.Pattern[str] | None = None,
        groups: list[SearchGroup] | None = None,
    ) -> None:
        self.original = original
        self.regex_mode = regex_mode
        self.raw_regex = raw_regex
        self.groups = groups or []

    def matches(self, line: str) -> bool:
        if self.regex_mode:
            assert self.raw_regex is not None
            return bool(self.raw_regex.search(line))

        for group in self.groups:
            if not all(pattern.search(line) for pattern in group.include):
                continue
            if any(pattern.search(line) for pattern in group.exclude):
                continue
            return True

        return False

    def highlight_patterns(self) -> list[re.Pattern[str]]:
        if self.regex_mode:
            assert self.raw_regex is not None
            return [self.raw_regex]

        patterns: list[re.Pattern[str]] = []
        for group in self.groups:
            patterns.extend(group.include)
        return patterns

    def as_dict(self) -> dict[str, Any]:
        if self.regex_mode:
            return {
                "mode": "regex",
                "regex": self.raw_regex.pattern if self.raw_regex else "",
            }

        return {
            "mode": "expression",
            "groups": [
                {
                    "include": group.include_display,
                    "exclude": group.exclude_display,
                }
                for group in self.groups
            ],
        }


def _wildcard_to_regex(term: str) -> str:
    parts: list[str] = []

    for char in term:
        if char == "*":
            parts.append(".*")
        elif char == "?":
            parts.append(".")
        else:
            parts.append(re.escape(char))

    return "".join(parts)


def _compile_term(term: str) -> re.Pattern[str]:
    return re.compile(_wildcard_to_regex(term), re.IGNORECASE)


def _split_or_groups(pattern: str) -> list[str]:
    groups: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    escaped = False

    for char in pattern:
        if escaped:
            buffer.append(char)
            escaped = False
            continue

        if char == "\\":
            buffer.append(char)
            escaped = True
            continue

        if char in ('"', "'"):
            if quote is None:
                quote = char
            elif quote == char:
                quote = None

            buffer.append(char)
            continue

        if char == "|" and quote is None:
            groups.append("".join(buffer).strip())
            buffer = []
            continue

        buffer.append(char)

    groups.append("".join(buffer).strip())
    return [group for group in groups if group]


def _tokenize_group(group: str) -> list[str]:
    prepared: list[str] = []
    quote: str | None = None
    escaped = False

    for char in group:
        if escaped:
            prepared.append(char)
            escaped = False
            continue

        if char == "\\":
            prepared.append(char)
            escaped = True
            continue

        if char in ('"', "'"):
            if quote is None:
                quote = char
            elif quote == char:
                quote = None

            prepared.append(char)
            continue

        if char in ("&", "!") and quote is None:
            prepared.extend([" ", char, " "])
        else:
            prepared.append(char)

    lexer = shlex.shlex("".join(prepared), posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""

    return list(lexer)


def compile_search(pattern: str) -> SearchExpression:
    pattern = pattern.strip()

    if not pattern:
        return SearchExpression(pattern, regex_mode=False, groups=[])

    if pattern.lower().startswith("re:"):
        raw = pattern[3:].strip()

        if not raw:
            raise ValueError("Regex nach 're:' fehlt")

        try:
            regex = re.compile(raw, re.IGNORECASE)
        except re.error as err:
            raise ValueError(f"Ungültiger Regex: {err}") from err

        return SearchExpression(
            pattern,
            regex_mode=True,
            raw_regex=regex,
        )

    groups: list[SearchGroup] = []

    for group_text in _split_or_groups(pattern):
        tokens = _tokenize_group(group_text)

        include: list[re.Pattern[str]] = []
        exclude: list[re.Pattern[str]] = []
        include_display: list[str] = []
        exclude_display: list[str] = []

        negate_next = False

        for token in tokens:
            if token == "&":
                continue

            if token == "!":
                negate_next = True
                continue

            if token.startswith("!") and len(token) > 1:
                negate_next = True
                token = token[1:]

            if not token:
                continue

            compiled = _compile_term(token)

            if negate_next:
                exclude.append(compiled)
                exclude_display.append(token)
                negate_next = False
            else:
                include.append(compiled)
                include_display.append(token)

        if negate_next:
            raise ValueError("Nach '!' fehlt ein Suchbegriff")

        groups.append(
            SearchGroup(
                include=include,
                exclude=exclude,
                include_display=include_display,
                exclude_display=exclude_display,
            )
        )

    if not groups:
        raise ValueError("Kein gültiger Suchbegriff")

    return SearchExpression(
        pattern,
        regex_mode=False,
        groups=groups,
    )
