"""Turns a unified-diff patch into something the reviewer can use.

GitHub gives each changed file a 'patch' like:

    @@ -10,4 +10,5 @@ def foo():
         x = 1
    -    y = 2
    +    y = 3
    +    z = 4

We need three things from it:
- added_lines:       new-file line numbers that this PR added (what we review)
- commentable_lines: new-file line numbers GitHub lets us comment on
                     (added + unchanged context lines shown in the diff)
- annotated:         the patch with real line numbers printed on each line, so
                     the LLM can point at exact lines instead of guessing
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass
class ParsedPatch:
    added_lines: set[int] = field(default_factory=set)
    commentable_lines: set[int] = field(default_factory=set)
    annotated: str = ""


def parse_patch(patch: str) -> ParsedPatch:
    result = ParsedPatch()
    out: list[str] = []
    new_line: int | None = None

    for raw in patch.splitlines():
        header = HUNK_HEADER.match(raw)
        if header:
            new_line = int(header.group(1))
            out.append(raw)
            continue
        if new_line is None or raw.startswith("\\"):  # "\ No newline at end of file"
            continue

        if raw.startswith("+"):
            result.added_lines.add(new_line)
            result.commentable_lines.add(new_line)
            out.append(f"{new_line:>5} + {raw[1:]}")
            new_line += 1
        elif raw.startswith("-"):
            out.append(f"{'':>5} - {raw[1:]}")  # removed lines have no new-file number
        else:
            result.commentable_lines.add(new_line)
            out.append(f"{new_line:>5}   {raw[1:]}")
            new_line += 1

    result.annotated = "\n".join(out)
    return result
