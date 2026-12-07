"""Number extraction and tie-out for finance commentary.

Pure standard library, no API calls. Two public entry points:

    extract_numbers(text)        -> list[Num]   every figure in a piece of text
    tie_out(text, allowed)       -> list[TieOut] each figure traced to a source, or not

Design notes (read before changing):

* Matching is on MAGNITUDE. "(£5,440)", "-£5,440" and "£5,440 adverse" all carry
  the value 5440. Direction is checked separately through the (F)/(A) label
  checks in deterministic.py, because commentary states direction in words far
  more often than with a minus sign.
* A figure matches a source when it agrees to the precision the writer showed.
  "£1.25m" agrees to 1,250,000 give or take 5,000; "4.9%" agrees to 4.85 to 4.95;
  "£18,490" agrees to 18,489.50. A figure never matches a neighbour one unit away.
* Years, calendar dates, list numbering and code-like tokens (Q4, FY2026, 2A,
  CN-0412) are recognised and kept out of the tie-out, so they do not raise
  false alarms. Dates are returned separately by extract_dates() and get their
  own check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

MONTHS = (
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep sept oct nov dec"
).split()
_MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
_MONTH_CANON = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

# Tokens that look like numbers but are references, never figures.
DEFAULT_IGNORE_PATTERNS = [
    r"\b(?:FRS|IFRS|IAS|ASC|SSAP|ISA)\s?\d+[A-Za-z]?\b",   # accounting standards
]

_SCALES = {
    "k": 1e3, "thousand": 1e3,
    "m": 1e6, "mn": 1e6, "million": 1e6,
    "bn": 1e9, "billion": 1e9,
}

_NUM_RE = re.compile(
    r"""
    (?P<sign>[-−+])?                      # leading sign: hyphen, true minus or plus
    (?P<cur>£)?
    (?P<sign2>[-−])?                      # sign after the pound sign, e.g. £-340
    (?P<int>\d{1,3}(?:,\d{3})+|\d+)
    (?:\.(?P<dec>\d+))?
    (?P<suf>(?:\s?(?:million|billion|thousand)|bn|mn|m|k)(?![A-Za-z]))?
    (?P<pct>\s?(?:%|per\s?cent\b|percentage\s+points?\b|ppts?\b|pp\b))?
    """,
    re.X | re.I,
)

_LIST_RE = re.compile(r"^[ \t>]*(?:#{1,6}[ \t]*)?(?:\*\*)?(\d{1,2})[.)](?=\s)", re.M)
_COUNT_WORDS = {
    "zero": 0, "nil": 0, "none": 0, "no": 0,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
}


@dataclass
class Num:
    """One figure found in text."""
    value: float          # magnitude, always >= 0
    raw: str              # the text as written
    kind: str             # money | pct | plain   (pct covers % and percentage points)
    start: int
    end: int
    decimals: int = 0
    scale: float = 1.0
    negative: bool = False

    @property
    def unit(self) -> float:
        """Smallest step the writer showed, in the figure's own units."""
        return self.scale * (10 ** -self.decimals)

    @property
    def tolerance(self) -> float:
        """Half the last shown digit, with a hair of slack for float noise."""
        if self.kind == "money" and self.scale == 1.0 and self.decimals == 0:
            return 0.5 + 1e-9          # whole pounds agree to pence amounts
        return self.unit * 0.5 * (1 + 1e-6) + 1e-9

    def agrees_to(self, target: float) -> bool:
        return abs(self.value - abs(float(target))) <= self.tolerance


@dataclass
class Allowed:
    """A figure the output is permitted to state, and where it comes from."""
    value: float
    kind: str = "any"      # money | pct | count | any
    source: str = ""       # e.g. "input: ytd_actual_revenue" or "derived: FY shortfall"


@dataclass
class TieOut:
    num: Num
    traced: bool
    source: str = ""       # label of the Allowed it matched, or "" if untraced
    hint: str = ""         # for untraced figures: a possible sum, difference or ratio


@dataclass
class DateRef:
    raw: str
    day: Optional[int]
    month: int
    year: Optional[int]
    start: int = 0


def _ignore_spans(text: str, patterns: Iterable[str]) -> list[tuple[int, int]]:
    spans = []
    for pat in patterns:
        for m in re.finditer(pat, text, flags=re.I):
            spans.append((m.start(), m.end()))
    return spans


def _in_spans(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= pos < b for a, b in spans)


def _date_spans(text: str) -> list[tuple[int, int]]:
    """Character spans of the day and year parts of calendar dates."""
    spans = []
    # 31 July 2026 / 31st July / 7 Nov
    for m in re.finditer(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:{_MONTH_ALT})\b\.?(?:,?\s+(\d{{4}}))?", text, flags=re.I
    ):
        spans.append((m.start(1), m.end(1)))
        if m.group(2):
            spans.append((m.start(2), m.end(2)))
    # July 31, 2026 / November 7
    for m in re.finditer(
        rf"\b(?:{_MONTH_ALT})\b\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!\s*(?:%|months?|days?|weeks?|years?|FTE))"
        rf"(?:,?\s+(\d{{4}}))?",
        text, flags=re.I,
    ):
        # "May 12 units" style collisions are rare; a following 4-digit year or end of phrase is typical
        spans.append((m.start(1), m.end(1)))
        if m.group(2):
            spans.append((m.start(2), m.end(2)))
    # July 2026
    for m in re.finditer(rf"\b(?:{_MONTH_ALT})\b\.?,?\s+((?:19|20)\d{{2}})\b", text, flags=re.I):
        spans.append((m.start(1), m.end(1)))
    return spans


def extract_numbers(text: str, ignore_patterns: Iterable[str] = ()) -> list[Num]:
    """Return every figure in `text`, skipping dates, years, list numbers and codes."""
    if not text:
        return []
    ignore = _ignore_spans(text, list(DEFAULT_IGNORE_PATTERNS) + list(ignore_patterns))
    ignore += _date_spans(text)
    ignore += [(m.start(1), m.end(1)) for m in _LIST_RE.finditer(text)]

    out: list[Num] = []
    for m in _NUM_RE.finditer(text):
        i_start = m.start("int")
        if _in_spans(i_start, ignore):
            continue
        tok_start = m.start()
        before = text[tok_start - 1] if tok_start > 0 else ""
        before2 = text[tok_start - 2] if tok_start > 1 else ""
        after = text[m.end()] if m.end() < len(text) else ""

        sign = m.group("sign") or ""
        cur = m.group("cur")
        # A hyphen between two things is a range or a code, not a minus sign.
        if sign and (before.isalnum() or before in ")%£"):
            if sign in "-−" and before.isalpha() and not cur:
                continue                      # CN-0412, COVID-19, mid-2026
            sign = ""
            tok_start = m.start("cur") if cur else i_start
        if not cur:
            if before.isalpha() or before == "_":
                continue                      # Q4, FY2026, H1, v2
            if before in ".," and before2.isdigit():
                continue                      # tail of a number we could not parse cleanly
            if before in "-/–" and before2.isalpha() and not sign:
                continue                      # CN-0412 style codes
        suf = (m.group("suf") or "").strip().lower()
        pct = (m.group("pct") or "").strip().lower()
        if after.isalpha() and not pct and not suf:
            continue                          # 2A, 1st, 3rd, 12th, 4x
        if after == "_":
            continue

        int_txt = m.group("int")
        dec_txt = m.group("dec") or ""
        value = float(int_txt.replace(",", "") + ("." + dec_txt if dec_txt else ""))
        scale = _SCALES.get(suf, 1.0)
        kind = "money" if cur else ("pct" if pct else "plain")
        if cur and pct:
            kind = "money"

        # Bare four-digit years (1990 to 2099): not figures.
        if (kind == "plain" and not dec_txt and scale == 1.0 and "," not in int_txt
                and len(int_txt) == 4 and 1990 <= value <= 2099):
            continue

        negative = sign in ("-", "−") or bool(m.group("sign2"))
        # Bracketed money, e.g. (£5,440), is the accountant's negative.
        if cur and before == "(" and after == ")" and not sign:
            negative = True

        end = m.end()
        raw = text[tok_start:end].strip()
        out.append(Num(value=value * scale, raw=raw, kind=kind, start=tok_start, end=end,
                       decimals=len(dec_txt), scale=scale, negative=negative))
    return out


def extract_dates(text: str) -> list[DateRef]:
    """Calendar dates with at least a day or a year (bare month names are ignored)."""
    found: dict[int, DateRef] = {}
    for m in re.finditer(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_ALT})\b\.?(?:,?\s+((?:19|20)\d{{2}}))?", text, flags=re.I
    ):
        found[m.start()] = DateRef(m.group(0), int(m.group(1)), _MONTH_CANON[m.group(2).lower()],
                                   int(m.group(3)) if m.group(3) else None, m.start())
    covered = [(d.start, d.start + len(d.raw)) for d in found.values()]
    for m in re.finditer(rf"\b({_MONTH_ALT})\b\.?,?\s+((?:19|20)\d{{2}})\b", text, flags=re.I):
        if _in_spans(m.start(), covered):
            continue
        found[m.start()] = DateRef(m.group(0), None, _MONTH_CANON[m.group(1).lower()],
                                   int(m.group(2)), m.start())
    return [found[k] for k in sorted(found)]


def extract_count_words(text: str) -> list[tuple[int, int]]:
    """(value, position) for count words one..twenty and nil/none/zero/no."""
    out = []
    for m in re.finditer(r"\b[A-Za-z]+\b", text):
        w = m.group(0).lower()
        if w in _COUNT_WORDS:
            out.append((_COUNT_WORDS[w], m.start()))
    return out


def _kinds_compatible(num_kind: str, allowed_kind: str) -> bool:
    if allowed_kind == "any" or num_kind == "plain":
        return True
    if num_kind == "money":
        return allowed_kind == "money"
    if num_kind == "pct":
        return allowed_kind == "pct"
    return False


def find_source(num: Num, allowed: Iterable[Allowed]) -> Optional[Allowed]:
    best = None
    for a in allowed:
        if _kinds_compatible(num.kind, a.kind) and num.agrees_to(a.value):
            # prefer the closest agreeing source
            if best is None or abs(num.value - abs(a.value)) < abs(num.value - abs(best.value)):
                best = a
    return best


def allowed_from_inputs(inputs: dict, computed: Optional[dict] = None) -> list[Allowed]:
    """Every figure present in a prompt's inputs and Python-computed fields."""
    allowed: list[Allowed] = [Allowed(0.0, "any", "nil")]
    for key, val in (inputs or {}).items():
        if isinstance(val, bool) or val is None or val == "":
            continue
        if isinstance(val, (int, float)):
            allowed.append(Allowed(abs(float(val)), "any", f"input: {key}"))
        else:
            for n in extract_numbers(str(val)):
                kind = {"money": "money", "pct": "pct"}.get(n.kind, "any")
                allowed.append(Allowed(n.value, kind, f"input: {key} ({n.raw})"))
    for key, val in (computed or {}).items():
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            allowed.append(Allowed(abs(float(val)), "any", f"computed: {key}"))
    return allowed


def suggest_derivation(num: Num, allowed: Iterable[Allowed], limit: int = 60) -> str:
    """For an untraced figure, say whether it is a simple sum, difference or ratio
    of two source figures. Information for the reviewer only: it never turns a
    stray figure into a pass."""
    vals = []
    seen = set()
    for a in allowed:
        if a.value and a.value not in seen:
            seen.add(a.value)
            vals.append(a)
    vals = vals[:limit]
    for i, a in enumerate(vals):
        for b in vals[i + 1:]:
            if num.kind in ("money", "plain"):
                if num.agrees_to(a.value + b.value):
                    return f"equals {a.value:,.10g} + {b.value:,.10g}"
                if num.agrees_to(abs(a.value - b.value)):
                    hi, lo = max(a.value, b.value), min(a.value, b.value)
                    return f"equals {hi:,.10g} - {lo:,.10g}"
            if num.kind in ("pct", "plain"):
                for x, y in ((a.value, b.value), (b.value, a.value)):
                    if y and num.agrees_to(x / y * 100):
                        return f"equals {x:,.10g} / {y:,.10g} as a percentage"
    return ""


def tie_out(text: str, allowed: Iterable[Allowed], ignore_patterns: Iterable[str] = (),
            ignore_values: Iterable[float] = ()) -> list[TieOut]:
    """Trace every figure in `text` to a permitted source.

    Returns one TieOut per figure, in reading order. Untraced figures are the
    "stray numbers": figures a reader could act on that have no source.
    """
    allowed = list(allowed)
    ignore_values = [abs(float(v)) for v in ignore_values]
    results = []
    for n in extract_numbers(text, ignore_patterns):
        if any(n.agrees_to(v) for v in ignore_values):
            results.append(TieOut(n, True, "ignored by rule"))
            continue
        src = find_source(n, allowed)
        if src is not None:
            results.append(TieOut(n, True, src.source))
        else:
            results.append(TieOut(n, False, "", suggest_derivation(n, allowed)))
    return results


def contains_value(text: str, value: float, kind: str = "any",
                   ignore_patterns: Iterable[str] = ()) -> list[Num]:
    """All figures in `text` that agree to `value` (magnitude) and suit `kind`."""
    return [n for n in extract_numbers(text, ignore_patterns)
            if _kinds_compatible(n.kind, kind) and n.agrees_to(value)]


def fmt_money(v: float) -> str:
    return f"£{v:,.2f}" if abs(v - round(v)) > 1e-9 else f"£{v:,.0f}"
