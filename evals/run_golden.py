"""
Phase 7: golden-set evaluation - run the agents on fixed topics and compare quality to a baseline.

LLM output varies run to run, so we don't compare text; we compare AVERAGE scores with a tolerance.

    python evals/run_golden.py                    # compare with evals/baseline.json, exit 1 on regression
    python evals/run_golden.py --update-baseline  # after an intended improvement, save new numbers
    python evals/run_golden.py --limit 5          # quicker, cheaper run

Needs the same environment as the worker (ENV=local, TENSORZERO_URL, TAVILY_API_KEY, JWT_SECRET...).
"""
import argparse
import asyncio
import json
import os
import re
import sys
from statistics import mean

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.agents import build_graph, new_state  # noqa: E402
from app.config import Config  # noqa: E402
from app.eval import evaluate_report  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SECTIONS = ["Executive Summary", "Key Findings", "Analysis", "Conclusion"]
# hallucination_risk: lower is better, so a regression is an INCREASE
LOWER_IS_BETTER = {"hallucination_risk"}


def citation_metrics(report: str, n_sources: int) -> dict:
    body = report.split("\n## Sources")[0]
    cited = [int(n) for n in re.findall(r"\[(\d+)\]", body)]
    lines = [ln for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return {
        # every [n] points at a real source
        "citation_validity": 1.0 if not cited else sum(1 <= n <= n_sources for n in cited) / len(cited),
        # share of content lines that carry at least one citation
        "citation_coverage": (sum(bool(re.search(r"\[\d+\]", ln)) for ln in lines) / len(lines)) if lines else 0.0,
        "sections": sum(s.lower() in body.lower() for s in SECTIONS) / len(SECTIONS),
    }


async def evaluate_topic(cfg: Config, graph, topic: str) -> dict:
    state = await graph.ainvoke(new_state(topic, session_id="golden"))
    scores = await evaluate_report(cfg, f"golden-{topic[:20]}", topic, state["report"])
    return {"topic": topic, **scores, **citation_metrics(state["report"], len(state.get("sources", [])))}


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--update-baseline", action="store_true")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--tolerance", type=float, default=0.05)
    a = p.parse_args()

    topics = [t["topic"] for t in json.load(open(os.path.join(HERE, "golden.json")))]
    topics = topics[: a.limit] if a.limit else topics
    cfg = Config()
    graph = build_graph(cfg)
    sem = asyncio.Semaphore(3)

    async def one(t):
        async with sem:
            return await evaluate_topic(cfg, graph, t)

    rows = await asyncio.gather(*(one(t) for t in topics))
    metrics = sorted({k for r in rows for k in r if k != "topic"})
    averages = {m: round(mean(r[m] for r in rows if m in r), 3) for m in metrics}
    print(json.dumps(averages, indent=2))

    baseline_path = os.path.join(HERE, "baseline.json")
    if a.update_baseline:
        json.dump(averages, open(baseline_path, "w"), indent=2)
        print("Baseline updated.")
        return 0
    if not os.path.exists(baseline_path):
        print("No baseline yet - run with --update-baseline first.")
        return 0

    baseline = json.load(open(baseline_path))
    failed = []
    for m, base in baseline.items():
        now = averages.get(m)
        if now is None:
            continue
        worse = (now - base) if m in LOWER_IS_BETTER else (base - now)
        status = "REGRESSION" if worse > a.tolerance else "ok"
        print(f"{m:22s} baseline {base:.3f}  now {now:.3f}  {status}")
        if status == "REGRESSION":
            failed.append(m)
    if failed:
        print(f"Quality regressed on: {', '.join(failed)}")
        return 1
    print("Golden evals passed")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
