"""Public benchmark: the evidence each arm returns and, with --answers, the answer a small model gives from it.

    systemd-inhibit uv run python bench/public.py infobueso keenable ketch [--n N] [--answers] [--fresh]
    uv run python bench/public.py --build      # write both question files again

public.json has 200 questions, chosen with seed 2026; every five are 3 SimpleQA and 2 FRAMES, so any --n is a mix.
unseen.json (--set unseen) has another 200, seed 2027, never used to choose a setting: it checks those choices.
  120 from SimpleQA Verified by Google, 12 per topic. Licence: MIT.
      https://huggingface.co/datasets/google/simpleqa-verified
  80 from FRAMES by Google, 16 per reasoning type. Licence: Apache-2.0.
      https://huggingface.co/datasets/google/frames-benchmark
Both licences allow redistribution. Questions and reference answers are copied unchanged.

The ketch arm runs the program named by KETCH with an empty HOME and no *_API_KEY variables, except
the same Keenable key that infobueso uses.
The `full` arm is infobueso without its early stop; `nokeys` is infobueso as it is before --setup.
The wigolo arms use a running `wigolo serve`, one question at a time so that its engines do not refuse it.
Each arm keeps its own cache in results/SET-ARM.db, but spending is read from and written to the real ledger,
so the spending caps hold. Running again only does what is missing.
"""

import argparse
import asyncio
import csv
import io
import itertools
import json
import math
import os
import random
import re
import shutil
import statistics
import sys
import tempfile
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

import httpx  # noqa: E402

import grade  # noqa: E402
from infobueso import core, store as keys  # noqa: E402
from infobueso.store import Store  # noqa: E402

HERE = Path(__file__).parent
QUESTIONS = HERE / "public.json"
RESULTS = HERE / "results"
CONCURRENCY = 4
ENOUGH = core.ENOUGH
PAID = ("exa", "parallel", "octen")

SEED = 2026
HUB = "https://huggingface.co/datasets/google/"
SIMPLEQA = HUB + "simpleqa-verified/resolve/0dc97e0d28d8233463e005cdc4475cc2a13ba2dc/simpleqa_verified.csv"
FRAMES = HUB + "frames-benchmark/resolve/01448f9500f3a1d19d442c74b5c0f18b63bc7abc/test.tsv"
REASONING = ("Numerical reasoning", "Tabular reasoning", "Multiple constraints", "Temporal reasoning", "Post processing")


class NoConnection(Exception):
    pass


def _spread(rows: list[tuple[dict, list[str]]], amount: int, rng: random.Random) -> list[dict]:
    """Take one row of each group in turn; a row may belong to several groups."""
    rng.shuffle(rows)
    groups = sorted({group for _, belongs in rows for group in belongs})
    chosen: dict[str, dict] = {}
    while len(chosen) < amount:
        for group in groups:
            row = next((r for r, belongs in rows if group in belongs and r["id"] not in chosen), None)
            if row and len(chosen) < amount:
                chosen[row["id"]] = row
    picked = list(chosen.values())
    rng.shuffle(picked)
    return picked


def build(name: str, seed: int, skip: set[str]) -> None:
    def table(url: str, **kwargs) -> list[dict]:
        response = httpx.get(url, follow_redirects=True, timeout=60)
        response.raise_for_status()
        return list(csv.DictReader(io.StringIO(response.content.decode("utf-8")), **kwargs))

    rng = random.Random(seed)
    simple = _spread([
        (dict(id=f"sq-{r['original_index']}", source="simpleqa", q=r["problem"].strip(), answer=r["answer"].strip()),
         [r["topic"]]) for r in table(SIMPLEQA) if f"sq-{r['original_index']}" not in skip], 120, rng)
    frames = _spread([
        (dict(id=f"fr-{r['']}", source="frames", q=r["Prompt"].strip(), answer=r["Answer"].strip()),
         [kind for kind in REASONING if kind in r["reasoning_types"]]) for r in table(FRAMES, delimiter="\t") if f"fr-{r['']}" not in skip], 80, rng)
    rows = [row for at in range(40) for row in simple[3 * at:3 * at + 3] + frames[2 * at:2 * at + 2]]
    lines = ",\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    (HERE / f"{name}.json").write_text(f"[\n{lines}\n]\n", encoding="utf-8")


class ArmStore(Store):
    """An arm's own cache. Caps are checked against the real ledger, and what it spends is written there too."""

    def __init__(self, path: Path, real: Store):
        super().__init__(path)
        self.real, self.usd = real, 0.0

    def log(self, engine: str, ok: bool, seconds: float, usd: float) -> None:
        super().log(engine, ok, seconds, usd)
        if engine in PAID:
            self.usd += usd
        if (engine in PAID and usd) or engine == "google":  # google has a daily limit instead of a price
            self.real.log(engine, ok, seconds, usd)

    def month_usd(self, engine: str) -> float:
        return self.real.month_usd(engine)

    def total_usd(self, engine: str) -> float:
        return self.real.total_usd(engine)

    def count_since(self, engine: str, seconds: float) -> int:
        return self.real.count_since(engine, seconds)


def received(report) -> str:
    """What the agent would get, as in run.py."""
    opened = {p.number for p in report.pages}
    parts = [f"{r.title} {r.url} {r.date} {'' if n in opened else r.snippet[:core.snippet_size(report)]}"
             for n, r in enumerate(report.results, 1)]
    return "\n".join(parts + [p.text for p in report.pages])


async def _search(question: str, store: Store, **options) -> dict:
    report = await core.run(question, store=store, **options)
    if not report.used and any("ConnectError" in problem for problem in report.problems):
        raise NoConnection
    return dict(seconds=report.seconds, evidence=received(report), used=report.used, problems=report.problems)


SPLIT: dict[str, list[str]] = {}  # with --split: the sub-questions of each question, the same for every arm


async def infobueso(question: str, store: Store) -> dict:
    core.ENOUGH = ENOUGH  # arms run one after another
    return await _search(question, store, extra=SPLIT.get(question))


async def nokeys(question: str, store: Store) -> dict:
    if keys.load_keys():
        sys.exit("public.py: run the nokeys arm alone, with INFOBUESO_KEYS=/dev/null and no *_API_KEY variables")
    return await infobueso(question, store)


async def full(question: str, store: Store) -> dict:
    core.ENOUGH = math.inf
    return await _search(question, store)


async def keenable(question: str, store: Store) -> dict:
    return await _search(question, store, only=["keenable"], depth=1, pages=0)


async def ketch(question: str, store: Store) -> dict:
    """One call, or one per sub-question at the same time, as an agent that calls tools in parallel would do."""
    calls = await asyncio.gather(*(_ketch(q) for q in [question, *SPLIT.get(question, [])]))
    return dict(seconds=max(c["seconds"] for c in calls), evidence="\n".join(c["evidence"] for c in calls),
                used=calls[0]["used"], problems=[p for c in calls for p in c["problems"]])


async def _ketch(question: str) -> dict:
    with tempfile.TemporaryDirectory() as home:
        env = {name: value for name, value in os.environ.items()
               if not name.endswith("_API_KEY") and not name.startswith("XDG_")}
        if key := keys.load_keys().get("keenable"):  # the same key for everyone: without it Keenable limits the rate
            env["KETCH_KEENABLE_API_KEY"] = key
        started = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            os.environ["KETCH"], "search", "--backend", "keenable", "--limit", "10", "--", question,
            env=env | {"HOME": home}, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        problem, output = "", b""
        try:
            output, errors = await asyncio.wait_for(process.communicate(), 60)
            if process.returncode:
                lines = errors.decode(errors="replace").strip().splitlines()
                problem = (lines[0] if lines else f"exit {process.returncode}")[:200]
        except TimeoutError:
            problem = "timed out"
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
    if re.search(r"dial tcp|no such host|network is unreachable|connection refused", problem, re.I):
        raise NoConnection
    evidence = "" if problem else output.decode(errors="replace")
    return dict(seconds=time.monotonic() - started, evidence=evidence, used=["keenable"] if evidence.strip() else [],
                problems=[f"ketch: {problem}"] if problem else [])


async def _wigolo(question: str, depth: str) -> dict:
    """One search in a warm `wigolo serve`, as its authors recommend, with everything it returns as evidence."""
    started = time.monotonic()
    problems, found = [], {}
    try:
        async with httpx.AsyncClient(timeout=90) as http:
            response = await http.post("http://127.0.0.1:3333/v1/search",
                                       json={"query": question, "search_depth": depth, "max_results": 10})
            found = response.json()
            if response.is_error:
                problems.append(f"wigolo: HTTP {response.status_code}")
    except httpx.ConnectError:
        sys.exit("public.py: the wigolo arms need `wigolo serve` running")
    except (httpx.HTTPError, ValueError) as error:
        problems.append(f"wigolo: {type(error).__name__}")
    seconds = time.monotonic() - started
    parts = [f"{r['title']} {r['url']} {r.get('published_date') or ''} {r.get('snippet') or ''}\n"
             f"{r.get('markdown_content') or ''}" for r in found.get("results") or []]
    parts += [e.get("excerpt") or "" for e in found.get("evidence") or []]
    problems += [f"wigolo: {w.get('engine')} {w.get('code')}" for w in found.get("engine_warnings") or []]
    if not parts:
        problems.append(f"wigolo: {found.get('status')} {found.get('reason') or ''}")
    # It reads public search pages from this address, which refuse it when it asks often.
    await asyncio.sleep(float(os.environ.get("WIGOLO_PAUSE", "1")))
    return dict(seconds=seconds, evidence="\n".join(parts), used=found.get("engines_used") or [], problems=problems)


async def wigolo(question: str, store: Store) -> dict:
    return await _wigolo(question, "balanced")


async def wigolo_deep(question: str, store: Store) -> dict:
    return await _wigolo(question, "deep")


ARMS = {"wigolo": wigolo, "wigolo-deep": wigolo_deep, "infobueso": infobueso, "nokeys": nokeys, "full": full, "keenable": keenable, "ketch": ketch}


def save(path: Path, rows: dict[str, dict]) -> None:
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(list(rows.values()), handle, ensure_ascii=False, indent=1)
        handle.flush()
        os.fsync(handle.fileno())  # a sudden restart must not leave an empty file
    os.replace(temporary, path)


async def collect(name: str, questions: list[dict], rows: dict[str, dict], real: Store, prefix: str) -> None:
    gate = asyncio.Semaphore(1 if SPLIT or name.startswith("wigolo") else CONCURRENCY)

    async def one(item: dict) -> None:
        async with gate:
            store = ArmStore(RESULTS / f"{prefix}-{name}.db", real)
            try:
                got = await ARMS[name](item["q"], store)
            finally:
                store.db.close()
        evidence = got["evidence"]
        rows[item["id"]] = dict(
            id=item["id"], source=item["source"], found=grade.found(item["answer"], evidence),
            seconds=round(got["seconds"], 2), tokens=len(evidence) // 4, usd=store.usd, used=got["used"],
            problems=got["problems"], evidence=evidence)
        save(RESULTS / f"{prefix}-{name}.json", rows)

    async with asyncio.TaskGroup() as group:
        for item in questions:
            if item["id"] not in rows:
                group.create_task(one(item))


def sign_test(only_a: int, only_b: int) -> float:
    """Exact two-sided p: how likely a split at least this uneven is if neither arm were better."""
    total = only_a + only_b
    tail = sum(math.comb(total, i) for i in range(min(only_a, only_b) + 1))
    return min(1.0, 2 * tail / 2 ** total)


def _line(label: str, rows: list[dict]) -> str:
    def share(count: int, of: int) -> str:
        return f"{count / of:.0%}" if of else "-"

    graded = [r["grade"] for r in rows if "grade" in r]
    times = sorted(r["seconds"] for r in rows)
    return (f"{label:14} {len(rows):>4} {share(sum(r['found'] for r in rows), len(rows)):>6}"
            + "".join(f" {share(graded.count(kind), len(graded)):>{width}}"
                      for kind, width in (("CORRECT", 8), ("INCORRECT", 6), ("NOT_ATTEMPTED", 9)))
            + f" {statistics.median(times):>6.1f}s {times[min(int(len(times) * .95), len(times) - 1)]:>5.1f}s"
              f" {statistics.mean(r['tokens'] for r in rows):>7.0f} {statistics.mean(r['usd'] for r in rows) * 100:>8.2f}"
            + (f"  ({len(graded)} graded)" if graded and len(graded) < len(rows) else ""))


def report(results: dict[str, dict[str, dict]]) -> None:
    """The table, then each pair of arms on the questions both have."""
    print(f"{'arm':14} {'n':>4} {'found':>6} {'correct':>8} {'wrong':>6} {'not tried':>9} {'median':>7} {'p95':>6}"
          f" {'tokens':>7} {'USD/100':>8}")
    for name, rows in results.items():
        print(_line(name, list(rows.values())))
        for source in ("simpleqa", "frames"):
            if some := [r for r in rows.values() if r["source"] == source]:
                print(_line(f"  {source}", some))
    for a, b in itertools.combinations(results, 2):
        for label, right in (("found", lambda r: r["found"]),
                             ("correct", lambda r: r["grade"] == "CORRECT" if "grade" in r else None)):
            pairs = [(right(results[a][i]), right(results[b][i])) for i in results[a] if i in results[b]]
            pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
            if pairs:
                only_a, only_b = sum(x and not y for x, y in pairs), sum(y and not x for x, y in pairs)
                print(f"{a} vs {b} ({label}): only {a} {only_a}, only {b} {only_b},"
                      f" p = {sign_test(only_a, only_b):.3f}")
    for name, rows in results.items():
        if answered := [r for r in rows.values() if "reply" in r]:
            print(f"{name} answers step: {statistics.mean(r['answer_seconds'] for r in answered):.1f} s and"
                  f" {statistics.mean(r['answer_tokens'] for r in answered):.0f} + "
                  f"{statistics.mean(r.get('grade_tokens', 0) for r in answered):.0f} (answer + grading)"
                  " tokens per question")


async def split(questions: list[dict], path: Path) -> None:
    """Let the small model write the sub-questions once, without seeing any result."""
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    gate = asyncio.Semaphore(grade.CONCURRENCY)

    async def one(item: dict) -> None:
        async with gate:
            reply, _, _ = await grade.ask(
                "Write 2 to 4 web searches that together find the facts needed to answer the question. Each one looks for"
                " a different fact and makes sense alone. One per line, nothing else.\n\nQuestion: " + item["q"])
        lines = [re.sub(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+", "", line).strip() for line in reply.splitlines()]
        saved[item["id"]] = [line for line in lines if line][:4]
        path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")

    async with asyncio.TaskGroup() as group:
        for item in questions:
            if item["id"] not in saved:
                group.create_task(one(item))
    SPLIT.update({item["q"]: saved[item["id"]] for item in questions})


async def run(arms: list[str], questions: list[dict], answers: bool, fresh: bool, prefix: str = "public",
              regrade: bool = False) -> None:
    RESULTS.mkdir(exist_ok=True)
    real, results, failed = Store(), {}, []
    by_id = {item["id"]: item for item in questions}
    for name in arms:
        path = RESULTS / f"{prefix}-{name}.json"
        if fresh:
            for old in (path, *RESULTS.glob(f"{prefix}-{name}.db*")):
                old.unlink(missing_ok=True)
        rows = {r["id"]: r for r in json.loads(path.read_text(encoding="utf-8"))} if path.exists() else {}
        await collect(name, questions, rows, real, prefix)
        results[name] = {i: rows[i] for i in by_id}
        if regrade:
            for row in results[name].values():
                row.pop("grade", None)
        if answers:
            failed += await grade.answer(list(results[name].values()), by_id, lambda: save(path, rows))
    report(results)
    if failed:
        print(f"{len(failed)} model call(s) failed ({failed[0]}); run again to retry them.")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("arms", nargs="*", metavar="ARM", help=", ".join(ARMS))
    p.add_argument("--set", choices=["public", "unseen"], default="public", help="which 200 questions")
    p.add_argument("--split", action="store_true",
                   help="only the FRAMES questions, with sub-questions written by the small model for every arm")
    p.add_argument("--n", type=int, help="only the first N questions")
    p.add_argument("--answers", action="store_true", help="also answer from the evidence and grade the answers")
    p.add_argument("--regrade", action="store_true", help="with --answers: grade the saved answers again")
    p.add_argument("--fresh", action="store_true", help="forget the saved rows and cache of these arms")
    p.add_argument("--build", action="store_true", help="download the two datasets and write both question files")
    args = p.parse_args(argv)
    if args.build:
        build("public", SEED, set())
        seen = {row["id"] for row in json.loads(QUESTIONS.read_text(encoding="utf-8"))}
        build("unseen", SEED + 1, seen)
        return
    arms = list(dict.fromkeys(args.arms))
    if not arms or set(arms) - set(ARMS):
        p.error(f"choose arms among: {', '.join(ARMS)}")
    if args.n is not None and args.n < 1:
        p.error("--n must be at least 1")
    if "ketch" in arms and not shutil.which(os.environ.get("KETCH") or ""):
        sys.exit("public.py: the ketch arm needs KETCH=/path/to/ketch")
    if args.answers and not shutil.which(grade.command()[0]):
        sys.exit(f"public.py: {grade.command()[0]} is not installed; set ANSWER_COMMAND")
    questions = json.loads((HERE / f"{args.set}.json").read_text(encoding="utf-8"))
    prefix = args.set
    if args.split:
        if set(arms) - {"infobueso", "nokeys", "ketch"}:
            p.error("--split works with infobueso, nokeys and ketch")
        questions, prefix = [q for q in questions if q["source"] == "frames"], f"{args.set}-split"
    questions = questions[:args.n]
    try:
        if args.split:
            RESULTS.mkdir(exist_ok=True)
            asyncio.run(split(questions, RESULTS / f"{args.set}-queries.json"))
        asyncio.run(run(arms, questions, args.answers, args.fresh, prefix, args.regrade))
    except* NoConnection:
        sys.exit("public.py: no connection. Finished questions are saved; run the same command again.")


if __name__ == "__main__":
    main()
