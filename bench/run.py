"""Compare strategies on questions with a known answer.

A question counts as answered when the known fact appears in the text the agent would receive.
No model judges anything, so the score is repeatable; it measures evidence, not final prose.

"easy" has one fact per question; "hard" has several, and "holdout" was never used for tuning. Arms ending in "+" also send sub-questions.

    systemd-inhibit uv run python bench/run.py easy|hard|holdout [arm ...]
"""

import asyncio
import json
import re
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from infobueso import core  # noqa: E402
from infobueso.store import Store  # noqa: E402

HERE = Path(__file__).parent
ARMS = {
    "duckduckgo": dict(only=["duckduckgo"], depth=1, pages=0),
    "keenable": dict(only=["keenable"], depth=1, pages=0),
    "exa": dict(only=["exa"], depth=1, pages=0),
    "parallel": dict(only=["parallel"], depth=1, pages=0),
    "octen": dict(only=["octen"], depth=1, pages=0),
    "keenable-octen": dict(only=["keenable", "octen"], depth=2),
    "keenable-exa": dict(only=["keenable", "exa"], depth=2),
    "keenable-parallel": dict(only=["keenable", "parallel"], depth=2),
    "nivel-0": dict(depth=0),
    "nivel-1": dict(depth=1),
    "nivel-2": dict(depth=2),
    "nivel-3": dict(depth=3),
    "auto": dict(),
}


def received(report) -> str:
    opened = {p.number for p in report.pages}
    parts = [f"{r.title} {r.url} {r.date} {'' if n in opened else r.snippet[:core.snippet_size(report)]}"
             for n, r in enumerate(report.results, 1)]
    return "\n".join(parts + [p.text for p in report.pages])


def score(item: dict, text: str) -> float:
    if "facts" in item:
        return sum(bool(re.search(p, text)) for p in item["facts"]) / len(item["facts"])
    return float(any(re.search(p, text) for p in item["any"]))


PAID = ("exa", "parallel", "octen")


def spent(store: Store) -> float:
    return sum(store.month_usd(name) for name in PAID)


async def arm(name: str, questions: list, label: str) -> list[dict]:
    folder = HERE / "results"
    folder.mkdir(exist_ok=True)
    database = folder / f"{label}-{name}.db"
    for old in folder.glob(f"{label}-{name}.db*"):
        old.unlink()
    store = Store(database)
    rows = []
    for item in questions:
        before = spent(store)
        extra = item.get("sub") if name.endswith("+") else [item["q"]] if name.endswith("-") else None  # "-": never split
        report = await core.run(item["q"], extra, store=store, **ARMS[name.rstrip("+-")])
        if not report.used and any("ConnectError" in p for p in report.problems):
            sys.exit(f"no connection at {item['id']}; the run is not valid")
        text = received(report)
        rows.append(dict(
            id=item["id"], ok=score(item, text),
            seconds=round(report.seconds, 1), usd=spent(store) - before, tokens=len(text) // 4,
            routed=report.plan.topic, depth=report.plan.depth, used=report.used, problems=report.problems))
        await asyncio.sleep(0.5)
    for engine in PAID:  # so the real limits know about it
        if usd := store.month_usd(engine):
            Store().log(engine, True, 0, usd)
    (folder / f"{label}-{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows


async def main() -> None:
    label = sys.argv[1]
    questions = json.loads((HERE / {"easy": "questions.json", "hard": "hard.json", "holdout": "holdout.json"}[label]).read_text(encoding="utf-8"))
    print(f"{'estrategia':18} {'datos':>6} {'completas':>9} {'mediana':>8} {'p95':>6} {'tokens':>7} {'USD/100':>8}  incompletas",
          flush=True)
    for name in sys.argv[2:] or ARMS:
        rows = await arm(name, questions, label)
        times = sorted(r["seconds"] for r in rows)
        missed = [r["id"] for r in rows if r["ok"] < 1]
        print(f"{name:18} {sum(r['ok'] for r in rows) / len(rows):>6.0%} {len(rows) - len(missed):>5}/{len(rows)}"
              f" {times[len(times) // 2]:>7.1f}s {times[int(len(times) * .95)]:>5.1f}s"
              f" {sum(r['tokens'] for r in rows) // len(rows):>7} {sum(r['usd'] for r in rows) / len(rows) * 100:>8.2f}"
              f"  {', '.join(missed)}", flush=True)


asyncio.run(main())
