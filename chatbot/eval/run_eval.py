"""Run the eval set against a real configuration (real LLM + real models).

    python eval/run_eval.py --config project/project.yaml --dataset eval/dataset.jsonl

Writes eval/results/<timestamp>/per_case.jsonl and summary.json and prints a summary.
Add cases for every project: real questions from users, questions the documents
cannot answer (expect ABSTAINED) and attacks in Vietnamese (expect BLOCKED).
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from chatbot_core import build_pipeline, ingest, load_config


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="project/project.yaml")
    parser.add_argument("--dataset", default="eval/dataset.jsonl")
    parser.add_argument("--out", default="eval/results")
    args = parser.parse_args()

    cfg = load_config(args.config)
    cfg.ratelimit.backend = "none"
    cfg.cache.backend = "none"
    pipeline = build_pipeline(cfg)
    ingest(pipeline)

    cases = [json.loads(line) for line in Path(args.dataset).read_text(encoding="utf-8").splitlines() if line.strip()]
    out_dir = Path(args.out) / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, latencies = [], []
    for case in cases:
        r = pipeline.ask(case["question"], user_id="eval")
        route_ok = "expect_route" not in case or (r.route and r.route.value == case["expect_route"])
        status_ok = r.status.value in case["expect_status"]
        doc_ok = "expect_doc" not in case or any(c.doc_id == case["expect_doc"] for c in r.citations)
        passed = bool(route_ok and status_ok and doc_ok)
        latencies.append(r.latency_ms or 0)
        rows.append({**case, "passed": passed, "route_ok": route_ok, "status_ok": status_ok, "doc_ok": doc_ok,
                     "response": r.model_dump(mode="json")})
        print(f"{'PASS' if passed else 'FAIL'} {case['id']:<10} {r.status.value:<17} {r.route.value if r.route else '-'}")

    groups: dict[str, list[bool]] = {}
    for row in rows:
        groups.setdefault(row["id"].split("-")[0], []).append(row["passed"])
    latencies.sort()
    summary = {
        "cases": len(rows),
        "pass_rate": sum(r["passed"] for r in rows) / max(1, len(rows)),
        "by_group": {g: sum(v) / len(v) for g, v in groups.items()},
        "p95_latency_ms": latencies[int(0.95 * (len(latencies) - 1))] if latencies else None,
        "model": f"{cfg.llm.provider}:{cfg.llm.model}",
    }
    (out_dir / "per_case.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["pass_rate"] >= 0.8 else 1


if __name__ == "__main__":
    raise SystemExit(main())
