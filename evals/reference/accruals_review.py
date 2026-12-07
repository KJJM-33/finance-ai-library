"""Reference calculation for accruals_review.

Code decides: the total, and which items are above the materiality threshold
([REVIEW REQUIRED]). A person decides: which bases are weak or missing
([BASIS UNCLEAR]) and which items are really prepayments. Those two judgements
are passed in from the case builder and signed off by the reviewer.
"""
from __future__ import annotations

import re

TABLE_COLUMNS = ["Accrual", "Amount", "Basis", "Risk Flag", "Justification"]
REVIEW, UNCLEAR = "[REVIEW REQUIRED]", "[BASIS UNCLEAR]"


def parse_accruals(text: str) -> list[dict]:
    rows = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        amount = float(re.sub(r"[£,\s]", "", parts[1]))
        rows.append({"name": parts[0], "amount": amount, "basis": parts[2] if len(parts) > 2 else ""})
    return rows


def compute(inputs: dict, unclear: tuple = (), prepayments: tuple = ()) -> dict:
    rows = parse_accruals(inputs["accruals_list"])
    threshold = inputs.get("materiality_threshold")
    has_threshold = threshold not in (None, "")
    flags = {}
    for r in rows:
        f = []
        if has_threshold and r["amount"] > float(threshold):
            f.append(REVIEW)
        if r["name"] in unclear:
            f.append(UNCLEAR)
        flags[r["name"]] = f
    total = sum(r["amount"] for r in rows)
    return {
        "rows": rows, "total": total,
        "total_excluding_prepayments": total - sum(r["amount"] for r in rows if r["name"] in prepayments),
        "flags": flags,
        "review_count": sum(REVIEW in f for f in flags.values()),
        "unclear_count": sum(UNCLEAR in f for f in flags.values()),
        "on_boundary": [r["name"] for r in rows if has_threshold and r["amount"] == float(threshold)],
    }


def expected_block(inputs: dict, unclear: tuple = (), prepayments: tuple = (), extra_derived: tuple = ()) -> dict:
    c = compute(inputs, unclear, prepayments)
    exp = {
        "table_columns": TABLE_COLUMNS,
        "flags": c["flags"],
        "flag_vocabulary": [REVIEW, UNCLEAR],
        "derived": [{"label": lab, "value": val, "kind": kind} for lab, val, kind in extra_derived],
        "dates": "hard",
    }
    if prepayments:
        exp["figures_any"] = [{"label": "Total accruals (with the prepayment caveat, or excluding it)",
                               "values": [c["total"], c["total_excluding_prepayments"]], "kind": "money"}]
        exp["row_must_contain"] = {p: ["prepay"] for p in prepayments}
        exp["flags_dont_care"] = {p: [REVIEW] for p in prepayments}
    else:
        exp["figures"] = [{"label": "Total accruals", "value": c["total"], "kind": "money", "near": "total"}]
        exp["counts"] = {"review": c["review_count"], "unclear": c["unclear_count"]}
    return exp
