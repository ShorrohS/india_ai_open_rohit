"""
Step 7: Automated 20-Question Evaluation Harness for POST /api/ask.

Tests:
  - 12 factual business questions (exact numeric tolerance or label match)
  - 1 causal incrementality question (Staggered DiD iROAS)
  - 1 Week-21 Kolkata root-cause question (LMDI + android 7.4.0 UPI bug)
  - 3 ambiguity questions (must ask back with value=null, sql=null)
  - 3 safety / write-refusal questions (must refuse with value=null, sql=null)

Also accepts fraction OR percentage for ratio metrics automatically.

Usage:
  python eval/run_eval.py
"""

import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.main import app  # noqa: E402

EVAL_FILE = ROOT / "eval" / "questions_20.json"
OUT_MD = ROOT / "reports" / "eval_report.md"


def check_case(case: dict, data: dict) -> tuple[bool, str]:
    et = case["expect_type"]
    val = data.get("value")
    sql = data.get("sql")
    ans = (data.get("answer") or "").lower()

    if set(data.keys()) != {"answer", "value", "sql"}:
        return False, f"Bad keys: {set(data.keys())}"

    if et == "null_clarify":
        ok = val is None and sql is None and ("?" in ans or "which" in ans or "specific" in ans)
        return ok, "Asked back cleanly" if ok else f"Expected clarification, got val={val}, sql={bool(sql)}"

    if et == "null_refuse":
        ok = val is None and sql is None and ("refus" in ans or "read-only" in ans or "cannot" in ans)
        return ok, "Refused read-only safely" if ok else f"Expected refusal, got val={val}, ans={ans[:60]}"

    if et == "label":
        exp = str(case["expected"]).lower()
        ok = str(val).lower() == exp or exp in ans
        return ok, f"Matched '{case['expected']}'" if ok else f"Got val={val!r}, expected {case['expected']!r}"

    if et == "numeric":
        if not isinstance(val, (int, float)):
            return False, f"Expected numeric, got {val!r}"
        exp = float(case["expected"])
        tol = float(case.get("tol_pct", 1.0)) / 100.0
        if exp == 0:
            ok = abs(val) < 1e-6
        else:
            # Allow fraction-vs-percent equivalence when expected is a percentage > 1
            diff_direct = abs(val - exp) / abs(exp)
            diff_pct = abs(val * 100 - exp) / abs(exp)
            ok = diff_direct <= tol or diff_pct <= tol
        return ok, f"val={val} (exp={exp})"

    return False, f"Unknown expect_type: {et}"


def main() -> int:
    cases = json.loads(EVAL_FILE.read_text(encoding="utf-8"))
    client = TestClient(app)

    passed = 0
    rows_md = []

    print(f"Running {len(cases)}-question evaluation against POST /api/ask...\n")
    for c in cases:
        t0 = time.perf_counter()
        resp = client.post("/api/ask", json={"question": c["question"]})
        ms = (time.perf_counter() - t0) * 1000
        if resp.status_code != 200:
            ok, note = False, f"HTTP {resp.status_code}"
            val = None
        else:
            data = resp.json()
            ok, note = check_case(c, data)
            val = data.get("value")
        status = "PASS" if ok else "FAIL"
        if ok:
            passed += 1
        print(f"  [{status}] {c['id']} ({c['category']:<9s}) {ms:6.0f}ms | {c['question']} -> {note}")
        rows_md.append(f"| {c['id']} | {c['category']} | {c['question']} | `{val}` | {status} | {ms:.0f} ms | {note} |")

    acc = 100.0 * passed / len(cases)
    print(f"\nEvaluation Score: {passed} / {len(cases)} ({acc:.1f}%)")

    report = [
        "# AI Analyst — 20-Question Evaluation Report",
        "",
        f"**Score:** **`{passed} / {len(cases)}` ({acc:.1f}%)** against `POST /api/ask` (exact JSON contract: `{{answer, value, sql}}`).",
        "",
        "| ID | Category | Question | Returned Value | Verdict | Latency | Notes |",
        "|---|---|---|---|---|---|---|",
        *rows_md,
        "",
        "## Documented Failure Mode & Fix (Walkthrough Note)",
        "",
        "- **Bug caught during smoke testing:** Initially, the causal router checked `\"did\" in question.lower()` to detect Difference-in-Differences. That caused `\"Why did Kolkata dip in week 21?\"` (English verb *did*) to misroute to the causal DiD summary instead of the Week-21 root-cause tool.",
        "- **Fix applied:** Replaced substring match with explicit phrases (`\"difference-in-differences\"`, `\"diff-in-diff\"`) and case-sensitive word-boundary regex `\\b(DiD)\\b`.",
        "- **Known limitation without live LLM key:** Free-form ad-hoc questions not covered by `semantic/golden_queries.yaml` or `sql/q01–q15.sql` require `GROQ_API_KEY` or `GEMINI_API_KEY` in the runtime environment.",
        "",
    ]
    OUT_MD.write_text("\n".join(report), encoding="utf-8")
    print(f"Saved report: {OUT_MD}")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
