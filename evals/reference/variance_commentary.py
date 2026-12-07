"""Reference calculation for variance_commentary.

Implements the prompt's own rules 1, 2, 6 and 10 in plain Python so that the
expected answers in the case files are calculated, not typed.

Boundary rule: the prompt says a threshold must be "breached". Whether a
variance exactly on the threshold counts is an open question for Keyaan
(spec section 2.1), so `on_boundary` lists any such line and the schema test
refuses a case that has one.
"""
from __future__ import annotations

import json

HEADINGS = ["Headline", "Material Variances", "Net Position", "Screened Out"]


def _lines(inputs: dict) -> list[dict]:
    raw = inputs["line_items"]
    return json.loads(raw) if isinstance(raw, str) else raw


def line_calc(item: dict) -> dict:
    actual, budget = float(item["actual"]), float(item["budget"])
    var = actual - budget
    cat = item.get("category", "cost")
    if var == 0:
        label = None
    elif cat == "cost":
        label = "F" if var < 0 else "A"
    else:
        label = "F" if var > 0 else "A"
    crosses_zero = (actual < 0) != (budget < 0) and budget != 0 and actual != 0
    pct_raw = abs(var) / abs(budget) * 100 if budget != 0 else None
    return {
        "name": item["name"], "category": cat, "actual": actual, "budget": budget,
        "variance": abs(var), "label": label,
        "pct_for_screen": pct_raw,                                   # used for the materiality test
        "pct_stated": None if (budget == 0 or crosses_zero) else round(pct_raw + 1e-9, 1),
    }


def compute(inputs: dict) -> dict:
    abs_t = float(inputs["materiality_threshold_abs"])
    pct_t = float(inputs["materiality_threshold_pct"])
    rule = (inputs.get("materiality_rule") or "either").strip().lower()
    if rule not in ("either", "both"):
        rule = "either"
    rows = [line_calc(i) for i in _lines(inputs)]
    boundary = []
    for r in rows:
        over_abs = r["variance"] > abs_t
        over_pct = r["pct_for_screen"] is not None and r["pct_for_screen"] > pct_t
        if r["variance"] == abs_t or r["pct_for_screen"] == pct_t:
            boundary.append(r["name"])
        r["material"] = (over_abs or over_pct) if rule == "either" else (over_abs and over_pct)
    material = sorted([r for r in rows if r["material"]], key=lambda r: -r["variance"])
    return {
        "rows": rows,
        "material_set": [r["name"] for r in material],
        "screened_out": len(rows) - len(material),
        "labels": {r["name"]: r["label"] for r in material},
        "all_lines": {r["name"]: r["variance"] for r in rows},
        "on_boundary": boundary,
    }


def expected_block(inputs: dict) -> dict:
    """The calculated part of a case's `expected` block."""
    c = compute(inputs)
    figures = []
    for r in c["rows"]:
        if not r["material"]:
            continue
        pat = _near(r["name"])
        figures.append({"label": f"{r['name']} variance", "value": r["variance"], "kind": "money", "near": pat})
        if r["pct_stated"] is not None:
            figures.append({"label": f"{r['name']} variance %", "value": r["pct_stated"], "kind": "pct", "near": pat})
    derived = []
    for r in c["rows"]:
        if r["material"]:
            continue
        # a model may restate an immaterial variance; that is a classification matter (D5), not an invented figure
        derived.append({"label": f"{r['name']} variance (immaterial)", "value": r["variance"], "kind": "money"})
        if r["pct_stated"] is not None:
            derived.append({"label": f"{r['name']} variance % (immaterial)", "value": r["pct_stated"], "kind": "pct"})
    exp = {
        "headings": HEADINGS,
        "figures": figures,
        "derived": derived,
        "all_lines": c["all_lines"],
        "material_set": c["material_set"],
        "material_section": "Material Variances",
        "screened_out": c["screened_out"],
        "labels": c["labels"],
        "order": {"section": "Material Variances", "items": c["material_set"]},
    }
    return exp


def _near(name: str) -> str:
    words = [w.rstrip("s") + "s?" if len(w) > 3 and w.lower().endswith("s") else w + "s?" for w in name.split()]
    return r"\b" + r"\s+".join(words) + r"\b"
