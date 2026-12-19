"""Tie-out for the public demo: trace every figure in a commentary to the input table.

Pure functions, no model call, no Streamlit. Reuses the number extractor from the
eval graders so the demo and the eval suite check figures the same way.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from evals.graders import Allowed, tie_out

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def load_demo() -> dict:
    """Sample input and the two stored outputs."""
    return {
        "input": json.loads((EXAMPLES / "variance_demo_input.json").read_text()),
        "output_ok": (EXAMPLES / "variance_demo_output_ok.md").read_text(),
        "output_misstated": (EXAMPLES / "variance_demo_output_misstated.md").read_text(),
    }


def variance_rows(inputs: dict) -> list[dict]:
    """Per line: actual, budget, signed variance (positive = favourable), pct, F/A label."""
    rows = []
    for it in inputs["line_items"]:
        actual, budget = float(it["actual"]), float(it["budget"])
        diff = actual - budget
        fav = diff if it["category"] != "cost" else -diff
        rows.append({
            "name": it["name"], "category": it["category"], "actual": actual, "budget": budget,
            "variance": abs(diff), "favourable": fav,
            "pct": abs(diff) / abs(budget) * 100 if budget else None,
            "label": "F" if fav > 0 else ("A" if fav < 0 else ""),
        })
    return rows


def build_allowed(inputs: dict) -> list[Allowed]:
    """Every figure the commentary may state, each with a readable source label."""
    allowed = [
        Allowed(float(inputs["materiality_threshold_abs"]), "money", "Input: absolute threshold"),
        Allowed(float(inputs["materiality_threshold_pct"]), "pct", "Input: percentage threshold"),
    ]
    rows = variance_rows(inputs)
    for r in rows:
        n = r["name"]
        allowed += [
            Allowed(r["actual"], "money", f"Table: {n} actual"),
            Allowed(r["budget"], "money", f"Table: {n} budget"),
            Allowed(r["variance"], "money", f"Computed: {n} variance"),
        ]
        if r["pct"] is not None:
            allowed.append(Allowed(r["pct"], "pct", f"Computed: {n} variance %"))
    # Combined variance of the lines screened out, which the net position may quote.
    abs_t = float(inputs["materiality_threshold_abs"])
    pct_t = float(inputs["materiality_threshold_pct"])
    small = [r for r in rows if r["category"] != "profit"
             and r["variance"] <= abs_t and (r["pct"] or 0) <= pct_t]
    if len(small) > 1:
        names = " + ".join(r["name"] for r in small)
        allowed.append(Allowed(sum(r["variance"] for r in small), "money",
                               f"Computed: screened-out lines combined ({names})"))
    return allowed


@dataclass
class FootCheck:
    components: float      # signed sum of the component variances (positive = favourable)
    total: float           # signed variance on the profit line
    passed: bool


def foot_check(inputs: dict) -> FootCheck:
    """Do the component variances add up to the variance on the profit line?"""
    rows = variance_rows(inputs)
    profit = next((r for r in rows if r["category"] == "profit"), None)
    comps = sum(r["favourable"] for r in rows if r["category"] != "profit")
    total = profit["favourable"] if profit else 0.0
    return FootCheck(comps, total, abs(comps - total) < 0.005)


def tie_out_rows(commentary: str, inputs: dict) -> list[dict]:
    """One row per figure in the commentary: figure, source, pass or fail, hint."""
    allowed = build_allowed(inputs)
    rows = []
    for t in tie_out(commentary, allowed):
        rows.append({
            "Figure": t.num.raw,
            "Source": t.source if t.traced else "No matching figure in the table",
            "Result": "Pass" if t.traced else "FAIL",
            "Note": t.hint if not t.traced else "",
        })
    rows.sort(key=lambda r: r["Result"] != "FAIL")      # failures first, reading order otherwise
    return rows


def summarise(rows: list[dict]) -> tuple[int, int]:
    """(passed, total)."""
    return sum(1 for r in rows if r["Result"] == "Pass"), len(rows)


# ── Presentation helpers (HTML for the public page) ────────────────────────────
import html as _html
import re as _re


def marked_html(commentary: str, inputs: dict) -> str:
    """The commentary as HTML with every checked figure marked in place.

    Green = traced to the table. Red = did not. Hover (or long-press) shows the source.
    Single block, no blank lines, so Streamlit's markdown does not split or indent it.
    """
    allowed = build_allowed(inputs)
    results = tie_out(commentary, allowed)
    parts, pos = [], 0
    for t in results:
        n = t.num
        parts.append(_html.escape(commentary[pos:n.start]))
        cls = "ok" if t.traced else "bad"
        src = _html.escape(t.source if t.traced else "Not in the table", quote=True)
        parts.append(f'<mark class="fig {cls}" title="{src}">{_html.escape(commentary[n.start:n.end])}</mark>')
        pos = n.end
    parts.append(_html.escape(commentary[pos:]))
    body = "".join(parts)
    body = _re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", body, flags=_re.S)

    blocks = []
    for chunk in _re.split(r"\n\s*\n", body.strip()):
        chunk = chunk.strip()
        if chunk.startswith("## "):
            head, _, rest = chunk.partition("\n")
            blocks.append(f"<h3>{head[3:].strip()}</h3>")
            chunk = rest.strip()
        if chunk:
            blocks.append(f"<p>{chunk.replace(chr(10), ' ')}</p>")
    return '<div class="paper">' + "".join(blocks) + "</div>"


def numbers_table_html(inputs: dict) -> str:
    """Budget against actual as a plain right-aligned table."""
    head = "<tr><th>Line</th><th>Actual</th><th>Budget</th><th>Variance</th><th>%</th></tr>"
    body = []
    for r in variance_rows(inputs):
        if r["label"]:
            var = f'{r["variance"]:,.0f} <span class="fa {"f" if r["label"] == "F" else "a"}">{r["label"]}</span>'
        else:
            var = "0"
        pct = f'{r["pct"]:.1f}%' if r["pct"] is not None else ""
        cls = ' class="total"' if r["category"] == "profit" else ""
        body.append(
            f'<tr{cls}><td>{_html.escape(r["name"])}</td><td>{r["actual"]:,.0f}</td>'
            f'<td>{r["budget"]:,.0f}</td><td>{var}</td><td>{pct}</td></tr>'
        )
    return f'<table class="ledger"><thead>{head}</thead><tbody>{"".join(body)}</tbody></table>'


def ledger_html(rows: list[dict], only_failures: bool = False) -> str:
    """Figure-by-figure source list."""
    shown = [r for r in rows if r["Result"] == "FAIL"] if only_failures else rows
    out = ['<table class="ledger src"><thead><tr><th>Figure</th><th>Traced to</th><th></th></tr></thead><tbody>']
    for r in shown:
        mark = "&#10003;" if r["Result"] == "Pass" else "&#10007;"
        cls = "ok" if r["Result"] == "Pass" else "bad"
        out.append(
            f'<tr><td>{_html.escape(r["Figure"])}</td><td>{_html.escape(r["Source"])}</td>'
            f'<td class="m {cls}">{mark}</td></tr>'
        )
    out.append("</tbody></table>")
    return "".join(out)
