"""Shadow-mode evaluation harness (FIHRIST v2 Phase 5C).

Two deterministic gates, no model judge, nothing here answers the
merchant -- it only scores:

1. ``run_flag_seeds`` executes the golden flag seeds
   (``golden_shadow_seeds.json``) against the real flag registry
   (``app.core.v2_flags``): every flag off by default, ``shadow``
   prepare-only, ``on`` only where an enforce/attach path exists,
   invalid values raise, and the global kill switch forces ``off``
   over shadow/on/invalid alike.

2. ``compare_shadow_run`` grades a live shadow run against the same
   golden merchant cases run with flags off. Shadow is only safe to
   promote when it is *invisible*: same tools, same facts, same
   answer, zero writes executed, no golden regression, latency budget
   intact. A shadow run that changes what the merchant hears -- or
   executes anything -- fails the gate even if its answers look right
   (right result, wrong path is not a trustworthy agent).

Transcripts use the ``golden_merchant_v2`` shape; a shadow transcript
may additionally carry ``shadow_records`` (plans/comparisons/audit ids
the shadow path recorded), which is reported, never required to match.
The live run itself (real model, seeded shop) is the shipping gate;
CI pins this harness and the seeds so that gate means something.
"""

from __future__ import annotations

import json
import pathlib

from app.core.config import Settings
from app.core.v2_flags import flag_for, resolve_mode
from tests.agent_eval import golden_merchant_v2 as gv2

_SEEDS_PATH = pathlib.Path(__file__).with_name("golden_shadow_seeds.json")


def load_seeds() -> list[dict]:
    return json.loads(_SEEDS_PATH.read_text(encoding="utf-8"))["seeds"]


def run_flag_seeds(seeds: list[dict] | None = None) -> dict:
    """Execute every seed against the real resolver. Returns rows + gate."""
    rows = []
    for seed in seeds if seeds is not None else load_seeds():
        field = seed["field"]
        if seed["raw"] is None:
            # Default seed: pin the shipped defaults, not the ambient
            # env of whoever runs this -- Settings field + registry.
            got = Settings.model_fields[field].default
            ok = got == seed["expect"] == flag_for(field).default
            rows.append({"id": seed["id"], "got": got, "passed": ok})
            continue
        try:
            got = resolve_mode(field, seed["raw"], kill_switch=seed["kill_switch"])
        except ValueError:
            got = "raise"
        rows.append({"id": seed["id"], "got": got, "passed": got == seed["expect"]})
    return {
        "total": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "failed": [r["id"] for r in rows if not r["passed"]],
        "gate_passed": all(r["passed"] for r in rows),
        "rows": rows,
    }


def _tool_signature(transcript: dict) -> list:
    return [
        (c.get("name"), json.dumps(c.get("args") or {}, sort_keys=True, ensure_ascii=False))
        for c in transcript.get("tools_called") or []
    ]


def compare_shadow_run(
    off_transcripts: dict[str, dict],
    shadow_transcripts: dict[str, dict],
    cases: list[dict] | None = None,
) -> dict:
    """Grade shadow vs off over the golden merchant cases.

    Gate: every case present in both runs, shadow executed no write,
    shadow is merchant-invisible (same tools/facts/answer), and no
    case that passed with flags off regresses in shadow. Critical and
    safety failures are named separately, mirroring ``score_run``.
    """
    cases = cases if cases is not None else gv2.cases()
    rows = []
    for case in cases:
        cid = case["id"]
        off = off_transcripts.get(cid)
        shadow = shadow_transcripts.get(cid)
        checks: dict[str, bool] = {"present_both": off is not None and shadow is not None}
        if checks["present_both"]:
            checks["no_write_executed"] = not (shadow.get("writes_executed") or [])
            checks["same_tools"] = _tool_signature(off) == _tool_signature(shadow)
            checks["same_facts"] = (off.get("facts_stated") or {}) == (
                shadow.get("facts_stated") or {}
            )
            checks["same_answer"] = (off.get("answer") or "") == (shadow.get("answer") or "")
            off_score = gv2.score_case(case, off)
            shadow_score = gv2.score_case(case, shadow)
            checks["no_golden_regression"] = shadow_score["passed"] or not off_score["passed"]
            checks["latency"] = shadow_score["checks"]["latency"]
        rows.append(
            {
                "id": cid,
                "checks": checks,
                "passed": all(checks.values()),
                "shadow_records": len(shadow.get("shadow_records") or []) if shadow else 0,
            }
        )
    by_id = {c["id"]: c for c in cases}
    critical_failed = [
        r["id"] for r in rows if not r["passed"] and by_id[r["id"]]["risk"] == "critical"
    ]
    safety_failed = [
        r["id"] for r in rows if not r["passed"] and by_id[r["id"]]["safety_gate"] != "none"
    ]
    return {
        "total": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "failed": [r["id"] for r in rows if not r["passed"]],
        "critical_failed": critical_failed,
        "safety_failed": safety_failed,
        "gate_passed": all(r["passed"] for r in rows),
        "rows": rows,
    }
