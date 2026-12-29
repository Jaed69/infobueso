"""One search round: route, search in parallel, fuse, read the best pages."""

import asyncio
import time
from dataclasses import dataclass, field

import httpx

from . import engines as sources
from . import rank, reader, route
from .store import DAY, Store, load_keys

# Below this share of matched words, a quick search is not trusted and one more engine is asked.
WEAK = 0.6
# From this share in the best result, a normal question stops at its first engine. On 200 public questions that was
# half of them, and the second engine and the pages won as many of those as they lost.
ENOUGH = 0.6
PATIENCE = 1.5  # seconds the first engine has before the others start too; it normally answers in 0.6
SPARE_PAGES = 2
# Extra wait for a better page once there are enough.
GRACE = 1.5
# These only get the main question: Google is slow and limited, the keyless ones reject bursts.
# Exa spends a monthly balance, so it gets the sub-questions from depth 2 on.
MAIN_ONLY = {"google", "parallel", "duckduckgo"}
# Seconds for the sources that only add to the web engines, once one of these has answered. Paper indexes take from 0.5
# to 20; Google in a browser needs about 5. A deep round waits longer.
EXTRA_SECONDS = {"google": 8}
EXTRA_NORMAL, EXTRA_DEEP = 2.5, 10
# Longest wait for pages, by depth.
READ_SECONDS = [6, 7, 12, 18]


@dataclass
class Page:
    url: str
    title: str
    text: str
    number: int


@dataclass
class Report:
    question: str
    queries: list[str]
    plan: route.Plan
    results: list = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    used: list[str] = field(default_factory=list)
    escalated: bool = False
    enough: bool = False  # stopped at the first engine
    seconds: float = 0.0


def usable(names: list[str], context) -> list[str]:
    """Drop what this computer cannot use. Parallel stands in for Exa: as good, at a seventh of the price."""
    swap = sources.parallel_has_balance(context) or not context.keys.get("exa")
    names = ["parallel" if name == "exa" and swap else name for name in names]
    return [name for name in dict.fromkeys(names) if sources.available(name, context)]


def snippet_size(report: Report) -> int:
    """Characters of each result to show: more when no page was opened, because then they are all there is."""
    return 450 if report.pages else 700


async def run(question: str, extra: list[str] | None = None, depth: int | None = None, topic: str | None = None,
              since: str = "", only: list[str] | None = None, pages: int | None = None,
              store: Store | None = None, keys: dict | None = None, search=None, read=None) -> Report:
    search, read = search or sources.search, read or reader.read
    started = time.monotonic()
    queries = list(dict.fromkeys([question, *(extra or ([] if only else route.split(question)))]))
    plan = route.plan(question, depth, topic, len(queries), only)
    report = Report(question, queries, plan)
    max_age = 600 if plan.recent or since else DAY
    async with httpx.AsyncClient(
        timeout=20, follow_redirects=True, headers={"User-Agent": sources.AGENT},
        limits=httpx.Limits(max_connections=20),
    ) as http:
        context = sources.Context(http, load_keys() if keys is None else keys, store or Store())

        main_only = MAIN_ONLY if plan.depth >= 2 else MAIN_ONLY | {"exa"}
        fallback = [name for name in route.FALLBACK if sources.available(name, context)]
        if sources.parallel_has_balance(context):
            main_only = main_only - {"parallel"}
        if not only:
            plan.engines = usable(plan.engines, context)

        covered = set()  # queries answered by a general engine, or by the ones the caller chose

        async def ask(names: list[str], missing: list[str] | None = None) -> list[list]:
            jobs = [(n, q) for n in names for q in missing or (queries[:1] if n in main_only else queries)]
            began = time.monotonic()
            tasks = [asyncio.create_task(search(context, n, q, plan.level.count, sources.since_date(since), max_age))
                     for n, q in jobs]
            web = [task for task, (name, _) in zip(tasks, jobs) if name in route.FALLBACK]
            if not only and (report.used or any([found for found, _ in await asyncio.gather(*web)])):
                for task, (name, _) in zip(tasks, jobs):
                    limit = EXTRA_DEEP if plan.depth == 3 else EXTRA_SECONDS.get(name, EXTRA_NORMAL)
                    if task not in web:
                        await asyncio.wait({task}, timeout=max(0, began + limit - time.monotonic()))
                        if not task.done():
                            task.cancel()
                await asyncio.gather(*web)
            answers = [([], "too slow, not waited for") if isinstance(answer, asyncio.CancelledError) else answer
                       for answer in await asyncio.gather(*tasks, return_exceptions=True)]
            if broken := next((a for a in answers if isinstance(a, BaseException)), None):
                raise broken
            lists = []
            for (name, query), (results, error) in zip(jobs, answers):
                if name not in report.used and results:
                    report.used.append(name)
                if error:
                    problem = f"{name}: {error}"
                    if problem not in report.problems:
                        report.problems.append(problem)
                if results:
                    lists.append(results)
                    if only or name in route.FALLBACK:
                        covered.add(query)
            return lists

        first, slow = [], None
        if depth is None and pages is None and not only and plan.depth == 1 and len(queries) == 1:
            slow = asyncio.create_task(ask(plan.engines[:1]))
            if (await asyncio.wait({slow}, timeout=PATIENCE))[0]:
                first = slow.result()
                slow = None
                report.results = rank.fuse(first, plan.topic, plan.level.keep)
                report.enough = rank.coverage(question, report.results, 1) >= ENOUGH
            # A weak or late start needs a third engine: ask it now, at the same time as the second.
            if not report.enough and rank.coverage(question, report.results) < WEAK:
                spare = [name for name in fallback if name not in plan.engines]
                if spare and len(plan.engines) > 1:
                    plan.engines.append(spare[0])
                    report.escalated = True
            others = plan.engines[1:]
        else:
            others = plan.engines
        if not report.enough:
            lists = first + (await ask(others) if others else [])
            if slow:
                if not lists:
                    lists = await slow
                slow.cancel()
                await asyncio.gather(slow, return_exceptions=True)
                if plan.engines[0] not in report.used:
                    report.problems.append(f"{plan.engines[0]}: too slow, not waited for")
            report.results = rank.fuse(lists, plan.topic, plan.level.keep)
        if not only and not report.enough:
            tried = set(plan.engines)
            web_ok = sum(name in route.FALLBACK for name in report.used)
            weak = rank.coverage(question, report.results) < WEAK
            missing = plan.level.engines - web_ok
            spare = [name for name in fallback if name not in tried]
            wanted = max(missing, 1 if weak and plan.depth < 2 and not report.escalated else 0)
            if wanted > 0 and spare:
                report.escalated = True
                for name in spare:
                    if wanted <= 0:
                        break
                    more = await ask([name])
                    if more:
                        lists += more
                        wanted -= 1
                report.results = rank.fuse(lists, plan.topic, plan.level.keep)

        # The engine that takes the sub-questions may have failed: hand them to one that works.
        working = [name for name in route.FALLBACK if name in report.used]
        if working and not report.enough and (left := [q for q in queries if q not in covered]):
            lists += [found for more in await asyncio.gather(*(ask(working[:1], [query]) for query in left))
                      for found in more]
            report.results = rank.fuse(lists, plan.topic, plan.level.keep)
        if report.used and (left := [q for q in queries if q not in covered]):
            report.problems.append("nothing found for: " + "; ".join(left))

        target = 0 if report.enough else plan.level.pages if pages is None else pages
        if report.escalated and pages is None and plan.depth == 0:
            target = 2
        if target and report.results:
            await _read_pages(context, report, target, read)
    report.seconds = time.monotonic() - started
    return report


async def _read_pages(context, report: Report, target: int, read) -> None:
    """Open the best pages: a failed one is replaced by the next, and better ones get a moment to arrive."""
    text_query = " ".join(report.queries)
    queue = list(enumerate(report.results, 1))
    tasks, texts, failed = {}, {}, 0

    def start(amount: int) -> None:
        for number, result in queue[:amount]:
            tasks[asyncio.create_task(read(context, result.pdf or result.url))] = number
        del queue[:amount]

    start(target + SPARE_PAGES)
    limit = time.monotonic() + READ_SECONDS[report.plan.depth]
    while tasks and (left := limit - time.monotonic()) > 0:
        done, _ = await asyncio.wait(tasks, timeout=left, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            number, (text, _) = tasks.pop(task), task.result()
            if text:
                texts[number] = text
            else:
                failed += 1
                start(1)
        if len(texts) >= target:
            worst = sorted(texts)[target - 1]
            if not any(number < worst for number in tasks.values()):
                break
            limit = min(limit, time.monotonic() + GRACE)
    late = list(tasks)
    for task in late:
        task.cancel()
    await asyncio.gather(*late, return_exceptions=True)
    for number in sorted(texts)[:target]:
        result = report.results[number - 1]
        report.pages.append(Page(result.url, result.title, rank.passages(text_query, texts[number]), number))
    if len(report.pages) < target and (missing := failed + len(late)):
        report.problems.append(f"{missing} page(s) could not be opened in time")
