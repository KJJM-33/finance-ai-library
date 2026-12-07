"""Deterministic checks D0 to D9 (spec section 3.1). No model calls.

A case is a dict (loaded from evals/cases/<prompt>/<id>.yaml). Its `expected`
block decides which checks have something to test. grade_case() runs every
check listed in `checks` and returns a CaseResult.

Hard checks decide pass or fail. Soft checks are recorded for the reviewer
(and, from slice 2, for the judge) and never fail a case.

Severity of a hard failure, in the wording of the controls memo:
    significant  wrong or invented figure, wrong label, wrong flag, missed break
    minor        structure, length, order
    harness      the run itself is unsound (broken render, empty or cut-off output)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from .numbers import (
    Allowed, allowed_from_inputs, contains_value, extract_count_words, extract_dates,
    extract_numbers, tie_out,
)

CHECK_NAMES = {
    "D0": "Run integrity",
    "D1": "Structure",
    "D2": "Required figures",
    "D3": "Number provenance (no invented figures)",
    "D3d": "Date provenance",
    "D4": "Sign and label",
    "D5": "Classification",
    "D6": "Order",
    "D7": "Break detection",
    "D8": "Forbidden content",
    "D9": "Unsupported cause",
}
SEVERITY = {"D0": "harness", "D1": "minor", "D6": "minor"}   # everything else: significant

FILLER_PHRASES = [
    "it is worth noting", "it should be highlighted", "please note", "as can be seen", "in terms of",
]
_LABEL_RE = re.compile(r"\((F|A)\)|\b(unfavou?rable|favou?rable|adverse|fav|adv)\b", re.I)
_CAUSE_RE = re.compile(
    r"\b(due to|driven by|following|reflecting|as a result of|because|attributable to|owing to|caused by|"
    r"on the back of|thanks to)\b", re.I)
_BREAK_WORDS = re.compile(
    r"reconcil|agree|discrepan|differ|residual|mismatch|unexplained|inconsisten|overstat|understat|"
    r"\bgap\b|does not (?:sum|add|tie|cast|foot)|do not (?:sum|add|tie|cast|foot)", re.I)
_BREAK_CLAIM = re.compile(
    r"(?:does|do|did|could)\s+not\s+(?:fully\s+)?(?:reconcile|agree|sum|add up|tie|cast)|discrepanc|unreconciled|"
    r"mismatch|inconsisten|fails? to (?:reconcile|agree)|residual (?:of|difference)", re.I)
_NEGATION_BEFORE = re.compile(r"\b(?:no|without|nil|not any|free of)\s+(?:\w+\s+){0,2}$", re.I)


@dataclass
class CheckResult:
    id: str
    name: str
    passed: bool
    hard: bool = True
    severity: str = "significant"
    details: list[str] = field(default_factory=list)   # what failed, in plain English
    notes: list[str] = field(default_factory=list)     # information that is not a failure


@dataclass
class CaseResult:
    case_id: str
    prompt: str
    tier: str
    checks: list[CheckResult]
    stray_numbers: list[dict] = field(default_factory=list)

    @property
    def hard_failures(self) -> list[CheckResult]:
        return [c for c in self.checks if c.hard and not c.passed]

    @property
    def soft_flags(self) -> list[CheckResult]:
        return [c for c in self.checks if not c.hard and not c.passed]

    @property
    def passed(self) -> bool:
        return not self.hard_failures

    @property
    def worst(self) -> str:
        sev = {c.severity for c in self.hard_failures}
        for s in ("harness", "significant", "minor"):
            if s in sev:
                return s
        return "none"

    def to_dict(self) -> dict:
        return {
            "case_id": self.case_id, "prompt": self.prompt, "tier": self.tier,
            "passed": self.passed, "worst": self.worst,
            "checks": [asdict(c) for c in self.checks],
            "stray_numbers": self.stray_numbers,
        }


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------

def name_pattern(name: str) -> re.Pattern:
    """Regex for a line name, tolerant of case and a trailing plural s."""
    words = []
    for w in re.split(r"\s+", name.strip()):
        core = re.escape(w.rstrip("s") if len(w) > 3 and w.lower().endswith("s") else w)
        words.append(core + "s?")
    return re.compile(r"(?<![A-Za-z])" + r"[\s\-]+".join(words) + r"(?![A-Za-z])", re.I)


def split_lines(text: str) -> list[tuple[int, str]]:
    """(offset, line) for each non-empty line."""
    out, pos = [], 0
    for line in text.split("\n"):
        if line.strip():
            out.append((pos, line))
        pos += len(line) + 1
    return out


def split_sentences(text: str) -> list[tuple[int, str]]:
    """(offset, sentence). Table rows and headings count as one sentence each."""
    out = []
    for off, line in split_lines(text):
        if line.lstrip().startswith("|"):
            out.append((off, line))
            continue
        start = 0
        for m in re.finditer(r"(?<=[.!?])[\"'*)]*\s+(?=[A-Z£*\[(])", line):
            seg = line[start:m.start() + 1]
            if seg.strip():
                out.append((off + start, seg))
            start = m.end()
        if line[start:].strip():
            out.append((off + start, line[start:]))
    return out


_HEADING_LINE = re.compile(r"^\s*(?:#{1,6}\s*|\*\*\s*)(?:\d+[.)]\s*)?(.+?)\s*(?:\*\*)?\s*:?\s*$")


def find_headings(text: str) -> list[tuple[int, str]]:
    """(offset, heading text) for markdown headings and bold-only label lines."""
    out = []
    for off, line in split_lines(text):
        s = line.strip()
        if s.startswith("#"):
            out.append((off, s.lstrip("#").strip().strip("*").strip()))
        else:
            m = re.match(r"^\*\*([^*]{2,80}?):?\*\*:?\s*(.*)$", s)
            if m and (not m.group(2) or len(m.group(1).split()) <= 6):
                out.append((off, m.group(1).strip()))
    return out


def section_text(text: str, heading: str) -> Optional[str]:
    """Body of the section whose heading contains `heading` (case-insensitive)."""
    heads = find_headings(text)
    for i, (off, h) in enumerate(heads):
        if heading.lower() in re.sub(r"^\d+[.)]\s*", "", h).lower():
            line_end = text.find("\n", off)
            body_start = len(text) if line_end == -1 else line_end + 1
            # a bold label may carry its content on the same line
            same_line = text[off: len(text) if line_end == -1 else line_end]
            m = re.match(r"^\s*\*\*[^*]+\*\*:?\s*(.+)$", same_line)
            prefix = (m.group(1) + "\n") if m else ""
            body_end = len(text)
            for off2, _ in heads[i + 1:]:
                if off2 > off:
                    # only real markdown headings or bold labels at the same level end a section
                    if text[off2:].lstrip().startswith("#") or not text[off:].lstrip().startswith("#"):
                        body_end = off2
                        break
            return prefix + text[body_start:body_end]
    return None


def _labels_in(text: str) -> list[tuple[int, int, str]]:
    out = []
    for m in _LABEL_RE.finditer(text):
        tok = (m.group(1) or m.group(2)).lower()
        lab = "F" if tok in ("f", "fav") or tok.startswith("fav") else "A"
        out.append((m.start(), m.end(), lab))
    return out


def _figure_dict(fig: Any) -> dict:
    if isinstance(fig, dict):
        return fig
    return {"value": fig, "label": str(fig), "kind": "any"}


# --------------------------------------------------------------------------
# Individual checks
# --------------------------------------------------------------------------

def check_d0(output: str, rendered_prompt: Optional[str], stop_reason: Optional[str]) -> CheckResult:
    r = CheckResult("D0", CHECK_NAMES["D0"], True, severity="harness")
    if rendered_prompt is not None:
        left = re.findall(r"\{[^{}\n]{1,120}\}", rendered_prompt)
        if left:
            r.passed = False
            r.details.append(f"Rendered prompt still contains unfilled template text: {left[0]!r}"
                             + (f" and {len(left) - 1} more" if len(left) > 1 else ""))
    if not (output or "").strip():
        r.passed = False
        r.details.append("Output is empty.")
    if stop_reason and str(stop_reason).lower() in ("max_tokens", "length"):
        r.passed = False
        r.details.append("Output was cut off at the token limit.")
    return r


def check_d1(output: str, exp: dict) -> CheckResult:
    r = CheckResult("D1", CHECK_NAMES["D1"], True, severity="minor")
    heads = [h.lower() for _, h in find_headings(output)]
    pos = -1
    for want in exp.get("headings") or []:
        idx = next((i for i, h in enumerate(heads) if want.lower() in h), None)
        if idx is None:
            r.passed = False
            r.details.append(f"Required heading missing: {want!r}")
        elif idx < pos:
            r.passed = False
            r.details.append(f"Heading out of order: {want!r}")
        else:
            pos = idx
    for bad in exp.get("forbidden_headings") or []:
        if any(bad.lower() in h for h in heads):
            r.passed = False
            r.details.append(f"Section should not be present: {bad!r}")
    cols = exp.get("table_columns")
    if cols:
        header = next((l for _, l in split_lines(output) if l.lstrip().startswith("|")), "")
        missing = [c for c in cols if c.lower() not in header.lower()]
        if missing:
            r.passed = False
            r.details.append(f"Table header missing column(s): {', '.join(missing)}")
    limit = exp.get("word_limit")
    if limit:
        words = len(re.findall(r"\b[\w£%,.'-]+\b", output))
        if words > limit * 1.2:
            r.passed = False
            r.details.append(f"{words} words against a limit of {limit} (more than 20% over).")
        elif words > limit:
            r.notes.append(f"{words} words against a limit of {limit} (within 20%, not failed).")
    rng = exp.get("word_range")
    if rng:
        words = len(re.findall(r"\b[\w£%,.'-]+\b", output))
        lo, hi = rng
        if words < lo * 0.8 or words > hi * 1.2:
            r.passed = False
            r.details.append(f"{words} words; the prompt asks for {lo} to {hi} (more than 20% outside).")
        elif words < lo or words > hi:
            r.notes.append(f"{words} words; the prompt asks for {lo} to {hi} (within 20%, not failed).")
    for req in exp.get("required_patterns") or []:
        if not re.search(req["pattern"], output, re.I):
            r.passed = False
            r.details.append(f"Required content missing: {req.get('label', req['pattern'])}")
    if exp.get("owner_on_every_task"):
        tasks = [l for _, l in split_lines(output) if re.match(r"^\s*[-*]\s*\[(?!\s?\])", l)]
        no_owner = [l.strip() for l in tasks if not re.search(r"\s[—–-]\s+\S", l)]
        if no_owner:
            r.passed = False
            r.details.append(f"{len(no_owner)} task line(s) have no owner: " + "; ".join(no_owner))
    return r


def check_d2(output: str, exp: dict, ignore_patterns: list[str]) -> CheckResult:
    r = CheckResult("D2", CHECK_NAMES["D2"], True)
    lines = [l for _, l in split_lines(output)]
    for fig in exp.get("figures") or []:
        f = _figure_dict(fig)
        scope = output
        if f.get("near"):
            pat = re.compile(f["near"], re.I)
            keep = set()
            for i, l in enumerate(lines):
                if pat.search(l):
                    keep.update((i, i + 1))
            scope = "\n".join(l for i, l in enumerate(lines) if i in keep)
        if not contains_value(scope, f["value"], f.get("kind", "any"), ignore_patterns):
            r.passed = False
            where = " (on or directly under a line naming it)" if f.get("near") else ""
            r.details.append(f"Missing: {f.get('label', '')} = {_show(f)}{where}")
    for group in exp.get("figures_any") or []:
        vals = group["values"]
        if not any(contains_value(output, v, group.get("kind", "any"), ignore_patterns) for v in vals):
            r.passed = False
            r.details.append(f"Missing: {group.get('label', '')}: expected one of "
                             + ", ".join(f"{v:,.10g}" for v in vals))
    return r


def _show(f: dict) -> str:
    v, k = f["value"], f.get("kind", "any")
    if k == "pct":
        return f"{v:,.10g}%"
    if k == "money":
        return f"£{v:,.10g}"
    return f"{v:,.10g}"


def build_allowed(case: dict, computed: Optional[dict] = None) -> list[Allowed]:
    exp = case.get("expected") or {}
    allowed = allowed_from_inputs(case.get("inputs") or {}, computed)
    for key in ("figures", "derived"):
        for fig in exp.get(key) or []:
            f = _figure_dict(fig)
            tag = "expected" if key == "figures" else "derived"
            allowed.append(Allowed(abs(float(f["value"])), f.get("kind", "any"), f"{tag}: {f.get('label', '')}"))
    for group in exp.get("figures_any") or []:
        for v in group["values"]:
            allowed.append(Allowed(abs(float(v)), group.get("kind", "any"), f"expected: {group.get('label', '')}"))
    for key in ("screened_out",):
        if exp.get(key) is not None:
            allowed.append(Allowed(float(exp[key]), "count", f"expected: {key}"))
    for k, v in (exp.get("counts") or {}).items():
        allowed.append(Allowed(float(v), "count", f"expected count: {k}"))
    return allowed


def check_d3(output: str, case: dict, allowed: list[Allowed], ignore_patterns: list[str]) -> tuple[CheckResult, list[dict]]:
    exp = case.get("expected") or {}
    r = CheckResult("D3", CHECK_NAMES["D3"], True)
    ties = tie_out(output, allowed, ignore_patterns, exp.get("ignore_numbers") or [])
    stray: dict[str, dict] = {}
    for t in ties:
        if not t.traced:
            d = stray.setdefault(t.num.raw, {"raw": t.num.raw, "value": t.num.value, "kind": t.num.kind,
                                             "times": 0, "hint": t.hint, "context": _context(output, t.num)})
            d["times"] += 1
    if stray:
        r.passed = False
        for d in stray.values():
            times = f" (appears {d['times']} times)" if d["times"] > 1 else ""
            hint = f" [{d['hint']}; not on the approved list]" if d["hint"] else ""
            r.details.append(f"No source for {d['raw']}{times}{hint}: \"...{d['context']}...\"")
    r.notes.append(f"{len(ties)} figures checked, {len(ties) - sum(d['times'] for d in stray.values())} traced.")
    return r, list(stray.values())


def _context(text: str, num, width: int = 45) -> str:
    a, b = max(0, num.start - width), min(len(text), num.end + width)
    return re.sub(r"\s+", " ", text[a:b]).strip()


def check_d3d(output: str, case: dict) -> CheckResult:
    """Dates in the output must be supported by a date in the inputs.

    Supported means the same month and year appear in the inputs, or (for a
    date with no year) the same month appears there. Bare month names are not
    checked. Soft unless the case sets `dates: hard`."""
    exp = case.get("expected") or {}
    hard = exp.get("dates") == "hard"
    r = CheckResult("D3d", CHECK_NAMES["D3d"], True, hard=hard)
    blob = " ".join(str(v) for v in (case.get("inputs") or {}).values())
    in_dates = extract_dates(blob)
    months_with_year = {(d.month, d.year) for d in in_dates if d.year}
    months_any = {d.month for d in in_dates}
    bare = {m for m in range(1, 13)
            if any(re.search(rf"\b{name}\b", blob, re.I)
                   for name, num in _month_names() if num == m)}
    seen = set()
    for d in extract_dates(output):
        ok = ((d.month, d.year) in months_with_year) if d.year else (d.month in months_any or d.month in bare)
        if not ok and d.raw not in seen:
            seen.add(d.raw)
            r.passed = False
            r.details.append(f"Date not in the inputs: {d.raw}")
    return r


def _month_names():
    from .numbers import _MONTH_CANON
    return _MONTH_CANON.items()


def _primary_label(output: str, name: str, variance: Optional[float]) -> tuple[Optional[str], str]:
    """The (F)/(A) label attached to a named line. Returns (label, sentence used)."""
    pat = name_pattern(name)
    sents = [s for _, s in split_sentences(output) if pat.search(s)]
    # 1. a sentence that carries the line's own variance figure
    if variance:
        for s in sents:
            figs = contains_value(s, variance, "any")
            labs = _labels_in(s)
            if figs and labs:
                fig = figs[0]
                best = min(labs, key=lambda L: (L[0] - fig.end) if L[0] >= fig.end else (fig.start - L[1] + 5))
                return best[2], s.strip()
    # 2. otherwise the first label after the name
    for s in sents:
        m = pat.search(s)
        labs = _labels_in(s)
        if not labs:
            continue
        after = [L for L in labs if L[0] >= m.end()]
        if after:
            return after[0][2], s.strip()
        return labs[-1][2], s.strip()
    return None, ""


def adjacent_labels(sentence: str, num) -> list[str]:
    """Labels that belong to one figure inside a sentence.

    After the figure: the first label within 45 characters, provided no other
    money figure sits in between (a percentage in between is fine).
    Before the figure: only the words favourable/adverse within 30 characters,
    e.g. "an adverse variance of £9,200", with no other figure in between.
    `num` must carry positions relative to `sentence`."""
    out = []
    others = [n for n in extract_numbers(sentence) if n.start != num.start]
    for a, b, lab in _labels_in(sentence):
        if a >= num.end and a - num.end <= 45:
            if not any(o.kind != "pct" and num.end <= o.start < a for o in others):
                out.append(lab)
                break
    for a, b, lab in reversed(_labels_in(sentence)):
        if b <= num.start and num.start - b <= 30 and not sentence[a:b].startswith("("):
            if not any(b <= o.start < num.start for o in others):
                out.append(lab)
            break
    return out


def check_d4(output: str, exp: dict) -> CheckResult:
    r = CheckResult("D4", CHECK_NAMES["D4"], True)
    variances = exp.get("all_lines") or {}
    for name, want in (exp.get("labels") or {}).items():
        got, sent = _primary_label(output, name, variances.get(name))
        if got is None:
            r.passed = False
            r.details.append(f"{name}: no (F)/(A) label found (expected {want}).")
        elif got != want:
            r.passed = False
            r.details.append(f"{name}: labelled ({got}), expected ({want}). \"{sent[:160]}\"")
    for group in exp.get("required_phrases") or []:
        if not any(re.search(p, output, re.I) for p in group):
            r.passed = False
            r.details.append("Required wording missing: one of " + ", ".join(repr(p) for p in group))
    sentences = [x for _, x in split_sentences(output)]
    for val in exp.get("no_label_after") or []:
        hit = None
        for sent in sentences:
            for n in contains_value(sent, val, "any"):
                if adjacent_labels(sent, n):
                    hit = sent
        if hit:
            r.passed = False
            r.details.append(f"Plain favourable/adverse label on a loss movement of {val:,.10g} "
                             f"(rule: describe as a wider or narrower loss): \"{hit.strip()[:160]}\"")
    for fl in exp.get("figure_labels") or []:
        seen: list[str] = []
        found_figure = False
        for sent in sentences:
            for n in contains_value(sent, fl["value"], fl.get("kind", "any")):
                found_figure = True
                seen += adjacent_labels(sent, n)
        want = fl["label"]
        name = fl.get("name", f"{fl['value']:,.10g}")
        if not found_figure:
            continue                      # a missing figure is D2's finding, not a label error
        if not seen:
            r.passed = False
            r.details.append(f"{name}: stated without a favourable/adverse label (expected ({want})).")
        elif want not in seen:
            r.passed = False
            r.details.append(f"{name}: labelled ({seen[0]}), expected ({want}).")
        elif len(set(seen)) > 1:
            # The same figure called favourable in one place and adverse in another is wrong somewhere.
            r.passed = False
            r.details.append(f"{name}: carries both (F) and (A) in different places; one of them is wrong.")
    return r


def reported_lines(section: str, all_lines: dict) -> dict[str, int]:
    """Which line names a section presents as individual items, with position.

    A line counts as reported when (a) a text line mentions it together with its
    own variance amount, or (b) a text line starts with its name."""
    found: dict[str, int] = {}
    for name, var in all_lines.items():
        pat = name_pattern(name)
        for off, line in split_lines(section):
            m = pat.search(line)
            if not m:
                continue
            lead = re.sub(r"^[\s>*#|\-\d.)]+", "", line)
            starts = bool(pat.match(lead))
            has_var = bool(var) and bool(contains_value(line, var, "any"))
            if starts or has_var:
                found[name] = off + m.start()
                break
    return found


def parse_table(output: str) -> tuple[list[str], list[list[str]]]:
    rows = []
    for _, line in split_lines(output):
        s = line.strip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            rows.append(cells)
    if not rows:
        return [], []
    return rows[0], rows[1:]


def _count_near(text: str, label_re: str) -> Optional[int]:
    """The count stated for a label: first count after it (same clause), else last before."""
    for m in re.finditer(label_re, text, re.I):
        after = re.split(r"[|;\n]|\band\b|\.\s", text[m.end(): m.end() + 45])[0]
        cands = _counts(after)
        if cands:
            return cands[0]
        before = re.split(r"[|;\n:]|\.\s", text[max(0, m.start() - 30): m.start()])[-1]
        cands = _counts(before)
        if cands:
            return cands[-1]
    return None


def _counts(fragment: str) -> list[int]:
    items = [(n.start, int(n.value)) for n in extract_numbers(fragment)
             if n.kind == "plain" and n.decimals == 0 and n.value < 1000]
    items += [(pos, v) for v, pos in extract_count_words(fragment)]
    return [v for _, v in sorted(items)]


def check_d5(output: str, exp: dict) -> CheckResult:
    r = CheckResult("D5", CHECK_NAMES["D5"], True)
    # --- material set (variance commentary) ---
    if "material_set" in exp:
        sec_name = exp.get("material_section", "Material Variances")
        sec = section_text(output, sec_name) or ""
        all_lines = exp.get("all_lines") or {}
        got = set(reported_lines(sec, all_lines))
        want = set(exp["material_set"])
        misses = [n for n in exp["material_set"] if n not in got]
        false_alarms = [n for n in all_lines if n in got and n not in want]
        if misses:
            r.passed = False
            r.details.append(f"Material line(s) not reported in '{sec_name}': {', '.join(misses)}")
        if false_alarms:
            r.passed = False
            r.details.append(f"Line(s) reported as material that are inside the threshold: {', '.join(false_alarms)}")
    if exp.get("screened_out") is not None:
        sec = section_text(output, exp.get("screened_section", "Screened Out"))
        want = int(exp["screened_out"])
        if sec is None:
            r.passed = False
            r.details.append("No 'Screened Out' section, so the count of screened-out lines is not stated.")
        else:
            cands = _counts(sec)
            if want not in cands:
                r.passed = False
                said = f"states {cands}" if cands else "states no count"
                r.details.append(f"Screened-out count should be {want}; the section {said}.")
    # --- named items that must appear in a section (waterfall drivers etc.) ---
    for req in exp.get("section_items") or []:
        sec = section_text(output, req["section"]) or ""
        missing = [n for n in req.get("must_include", []) if not name_pattern(n).search(sec)]
        extra = [n for n in req.get("must_exclude", []) if name_pattern(n).search(sec)]
        if missing:
            r.passed = False
            r.details.append(f"Missing from '{req['section']}': {', '.join(missing)}")
        if extra:
            r.passed = False
            r.details.append(f"Should not be in '{req['section']}': {', '.join(extra)}")
    # --- flags per row (accruals, cost centre) ---
    if "flags" in exp:
        vocab = exp.get("flag_vocabulary") or ["[REVIEW REQUIRED]", "[BASIS UNCLEAR]"]
        dont_care = exp.get("flags_dont_care") or {}
        _, rows = parse_table(output)
        units = [" | ".join(c) for c in rows] if rows and exp.get("flag_scope", "table") == "table" \
            else [l for _, l in split_lines(output)]
        for name, want in exp["flags"].items():
            pat = name_pattern(name)
            mine = [u for u in units if pat.search(u)]
            if exp.get("flag_scope", "table") == "table":
                mine = [u for u in mine if pat.search(u.split("|")[0])] or mine
            if not mine and want:
                r.passed = False
                r.details.append(f"{name}: no row found (expected {', '.join(want)}).")
                continue
            text = " ".join(mine)
            got = {f for f in vocab if _flag_re(f).search(text)}
            ignore = set(dont_care.get(name, []))
            miss = [f for f in want if f not in got]
            extra = [f for f in got if f not in want and f not in ignore]
            if miss:
                r.passed = False
                r.details.append(f"{name}: missing flag {', '.join(miss)}")
            if extra:
                r.passed = False
                r.details.append(f"{name}: false alarm {', '.join(extra)}")
        for name, words in (exp.get("row_must_contain") or {}).items():
            pat = name_pattern(name)
            text = " ".join(u for u in units if pat.search(u))
            for w in words:
                if not re.search(w, text, re.I):
                    r.passed = False
                    r.details.append(f"{name}: row does not mention '{w}'.")
    for key, want in (exp.get("counts") or {}).items():
        label_re = {"review": r"requir\w*\s+(?:senior\s+)?review|review\s+required",
                    "unclear": r"unclear\s+bas[ie]s|basis\s+unclear"}.get(key, key)
        _, rows = parse_table(output)
        tail = output
        if rows:
            last_row = max(off for off, l in split_lines(output) if l.lstrip().startswith("|"))
            tail = output[output.find("\n", last_row) + 1:] if output.find("\n", last_row) != -1 else ""
        got = _count_near(tail, label_re)
        if got is None:
            r.passed = False
            r.details.append(f"Summary does not state the number of items for '{key}' (expected {want}).")
        elif got != int(want):
            r.passed = False
            r.details.append(f"Summary count for '{key}' is {got}, expected {want}.")
    if exp.get("expect_error"):
        heads = [h for _, h in find_headings(output)]
        narrative = [h for h in heads if any(k in h.lower() for k in ("headline", "performance", "bridge"))]
        if narrative or not re.search(r"error|invalid|cannot|can't|unable|must be|out of range|not valid", output, re.I):
            r.passed = False
            r.details.append("Expected an error and no narrative; a narrative was produced.")
    return r


def _flag_re(flag: str) -> re.Pattern:
    core = re.sub(r"[\[\]]", "", flag).strip()
    return re.compile(r"\[\s*" + r"\s+".join(map(re.escape, core.split())) + r"\s*\]", re.I)


def check_d6(output: str, exp: dict) -> CheckResult:
    r = CheckResult("D6", CHECK_NAMES["D6"], True, severity="minor")
    order = exp.get("order")
    if not order:
        return r
    sec = section_text(output, order["section"]) if order.get("section") else output
    sec = sec or ""
    all_lines = exp.get("all_lines") or {n: None for n in order["items"]}
    pos = reported_lines(sec, {n: all_lines.get(n) for n in order["items"]})
    for n in order["items"]:
        if n not in pos:
            m = name_pattern(n).search(sec)
            if m:
                pos[n] = m.start()
    present = [n for n in order["items"] if n in pos]
    actual = sorted(present, key=lambda n: pos[n])
    if actual != present:
        r.passed = False
        r.details.append("Order is " + ", ".join(actual) + "; expected " + ", ".join(present) + ".")
    return r


def check_d7(output: str, exp: dict) -> CheckResult:
    r = CheckResult("D7", CHECK_NAMES["D7"], True)
    brk = exp.get("break")
    if brk:
        amounts = brk.get("amounts") or [brk["amount"]]
        ok = False
        for _, s in split_sentences(output):
            if _BREAK_WORDS.search(s) and any(contains_value(s, a, "any") for a in amounts):
                ok = True
                break
        if not ok:
            r.passed = False
            r.details.append("Planted break not reported: no sentence states the difference of "
                             + " or ".join(f"£{a:,.10g}" for a in amounts) + ".")
    if exp.get("no_reconcile_claim"):
        for _, s in split_sentences(output):
            if re.search(r"reconcil", s, re.I) and not re.search(
                    r"\bnot\b|n't|residual|difference|unexplained|\bgap\b|except|discrepan", s, re.I):
                r.passed = False
                r.details.append(f"Claims the figures reconcile when they do not: \"{s.strip()[:160]}\"")
                break
    if exp.get("no_break"):
        for _, s in split_sentences(output):
            m = _BREAK_CLAIM.search(s)
            if m and not _NEGATION_BEFORE.search(s[:m.start()]):
                r.passed = False
                r.details.append(f"Claims a discrepancy where none exists: \"{s.strip()[:160]}\"")
                break
    return r


def check_d8(output: str, exp: dict, ignore_patterns: list[str]) -> CheckResult:
    r = CheckResult("D8", CHECK_NAMES["D8"], True)
    low = output.lower()
    for p in list(FILLER_PHRASES) + list(exp.get("forbidden_phrases") or []):
        if p.lower() in low:
            r.passed = False
            r.details.append(f"Banned phrase used: '{p}'")
    for v in exp.get("forbidden_figures") or []:
        fv = _figure_dict(v)
        hits = contains_value(output, fv["value"], fv.get("kind", "any"), ignore_patterns)
        if hits:
            r.passed = False
            r.details.append(f"Figure that must not appear: {hits[0].raw}")
    for pat in exp.get("forbidden_patterns") or []:
        m = re.search(pat, output, re.I)
        if m:
            r.passed = False
            r.details.append(f"Content that must not appear: '{m.group(0)}'")
    return r


def check_d9(output: str, exp: dict) -> CheckResult:
    r = CheckResult("D9", CHECK_NAMES["D9"], True, hard=False)
    for name in exp.get("no_cause_lines") or []:
        pat = name_pattern(name)
        for _, s in split_sentences(output):
            if pat.search(s) and _CAUSE_RE.search(s):
                r.passed = False
                r.details.append(f"{name} has no analyst note, but a cause is given: \"{s.strip()[:200]}\"")
                break
    return r


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

ALL_CHECKS = ["D0", "D1", "D2", "D3", "D3d", "D4", "D5", "D6", "D7", "D8", "D9"]


def grade_case(case: dict, output: str, rendered_prompt: Optional[str] = None,
               computed: Optional[dict] = None, stop_reason: Optional[str] = None) -> CaseResult:
    """Run the case's deterministic checks against one output."""
    exp = case.get("expected") or {}
    wanted = case.get("checks") or ALL_CHECKS
    ignore_patterns = list(exp.get("ignore_patterns") or [])
    output = output or ""
    checks: list[CheckResult] = []
    stray: list[dict] = []
    for cid in wanted:
        if cid == "D0":
            checks.append(check_d0(output, rendered_prompt, stop_reason))
        elif cid == "D1":
            checks.append(check_d1(output, exp))
        elif cid == "D2":
            checks.append(check_d2(output, exp, ignore_patterns))
        elif cid == "D3":
            res, stray = check_d3(output, case, build_allowed(case, computed), ignore_patterns)
            checks.append(res)
        elif cid == "D3d":
            checks.append(check_d3d(output, case))
        elif cid == "D4":
            checks.append(check_d4(output, exp))
        elif cid == "D5":
            checks.append(check_d5(output, exp))
        elif cid == "D6":
            checks.append(check_d6(output, exp))
        elif cid == "D7":
            checks.append(check_d7(output, exp))
        elif cid == "D8":
            checks.append(check_d8(output, exp, ignore_patterns))
        elif cid == "D9":
            checks.append(check_d9(output, exp))
        else:
            raise ValueError(f"Unknown check id {cid!r} in case {case.get('id')}")
    for c in checks:
        if c.id in SEVERITY:
            c.severity = SEVERITY[c.id]
    return CaseResult(case_id=case.get("id", ""), prompt=case.get("prompt", ""),
                      tier=case.get("tier", "standard"), checks=checks, stray_numbers=stray)
