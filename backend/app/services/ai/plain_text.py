"""
Keep em dashes out of Ask AI answers.

The prompt asks the model not to use them, and models still do. This turns
a dash used as punctuation into a comma, or a period when a new sentence
starts after it. Code (fenced blocks and `inline code`) is left as it is,
and so is an en dash between two numbers ("3–5 days").
"""

from __future__ import annotations

import re

_DASHES = "\u2014\u2015"   # em dash, horizontal bar
_EN_DASH = "\u2013"
_HOLD = set(" \t" + _DASHES + _EN_DASH + "`")


def _replace_plain(text: str, prev: str = "") -> str:
    """Replace punctuation dashes in text that holds no code."""
    if not any(c in text for c in _DASHES + _EN_DASH):
        return text

    def sub(m: re.Match) -> str:
        dash = m.group(0).strip()
        before = text[m.start() - 1] if m.start() > 0 else prev[-1:] if prev else ""
        after = text[m.end()] if m.end() < len(text) else ""
        # "3–5": an en dash between digits is a range, keep it.
        if dash == _EN_DASH and before.isdigit() and after.isdigit():
            return m.group(0)
        if not before or before == "\n":
            return m.group(0)   # a dash that starts a line is a bullet
        if not after or after == "\n":
            return "."
        if after.isupper():
            return ". "
        return ", "

    return re.sub(rf"[ \t]*[{_DASHES}{_EN_DASH}]+[ \t]*", sub, text)


class EmDashFilter:
    """Streaming version. ``feed`` returns the text that is safe to send;
    a trailing dash, space or backtick waits for the next chunk so the
    replacement can see what follows. ``finish`` returns the rest."""

    def __init__(self) -> None:
        self.pending = ""
        self.in_fence = False
        self.in_inline = False
        self.last = ""

    def feed(self, text: str) -> str:
        buf = self.pending + text
        cut = len(buf)
        while cut > 0 and buf[cut - 1] in _HOLD:
            cut -= 1
        self.pending = buf[cut:]
        return self._emit(buf[:cut])

    def finish(self) -> str:
        rest, self.pending = self.pending, ""
        return self._emit(rest, final=True)

    def _emit(self, text: str, final: bool = False) -> str:
        if not text:
            return ""
        out: list[str] = []
        i = 0
        plain_start = 0

        def flush(end: int) -> None:
            chunk = text[plain_start:end]
            if chunk:
                done = _replace_plain(chunk, self.last + "".join(out)[-1:])
                if final and done.endswith(", "):
                    done = done[:-2] + "."
                out.append(done)

        while i < len(text):
            if text.startswith("```", i):
                if not (self.in_fence or self.in_inline):
                    flush(i)
                self.in_fence = not self.in_fence
                out.append("```")
                i += 3
                plain_start = i
                continue
            if self.in_fence:
                out.append(text[i])
                i += 1
                plain_start = i
                continue
            if text[i] == "`":
                if not self.in_inline:
                    flush(i)
                self.in_inline = not self.in_inline
                out.append("`")
                i += 1
                plain_start = i
                continue
            if self.in_inline:
                out.append(text[i])
                i += 1
                plain_start = i
                continue
            i += 1
        if not (self.in_fence or self.in_inline):
            flush(len(text))
        result = "".join(out)
        if result:
            self.last = result[-1]
        return result


def strip_em_dashes(text: str | None) -> str | None:
    """The whole-text version, for answers that are not streamed."""
    if not text:
        return text
    f = EmDashFilter()
    return f.feed(text) + f.finish()
