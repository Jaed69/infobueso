"""One async adapter per source. Each returns a ranked list of Result or raises."""

import asyncio
import datetime
import html
import json
import os
import re
import shutil
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from urllib.parse import parse_qs, quote, unquote, urlsplit

import httpx

from .store import DAY, Store

SNIPPET = 700
AGENT = "infobueso (+https://github.com/Jaed69/infobueso)"
# Google in the browser: no account, few searches, stop at a captcha.
GOOGLE_PER_DAY = 25
# Exa's free balance is $10 a month; stop before it could cost anything.
EXA_MONTH_USD = 9.0
# Octen gives $5 once, not every month. Its Premier search needs a card, so the normal one is used.
OCTEN_TOTAL_USD = 4.5
# Parallel gives $5 a month; past this it goes back to its slower free service.
PARALLEL_MONTH_USD = 4.5


@dataclass
class Result:
    url: str
    title: str
    snippet: str = ""
    date: str = ""
    engine: str = ""
    citations: int | None = None
    pdf: str = ""
    engines: list[str] = field(default_factory=list)


class EngineError(Exception):
    """A source could not answer; the message is safe to show."""


@dataclass
class Context:
    http: httpx.AsyncClient
    keys: dict[str, str]
    store: Store


def clean(text, limit: int = SNIPPET) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    return re.sub(r"\s+", " ", text).strip()[:limit]


async def _json(ctx: Context, method: str, url: str, **kwargs):
    response = await ctx.http.request(method, url, **kwargs)
    if response.status_code != 200:
        raise EngineError(f"HTTP {response.status_code}")
    return response.json()


async def keenable(ctx, query, count, since):
    body = {"query": query, "max_results": count, "snippet_max_length": SNIPPET}
    if since:
        body["published_after"] = since
    if key := ctx.keys.get("keenable"):
        url, headers = "https://api.keenable.ai/v1/search", {"X-API-Key": key}
    else:
        url, headers = "https://api.keenable.ai/v1/search/public", {"X-Keenable-Title": "infobueso"}
    data = await _json(ctx, "POST", url, json=body, headers=headers)
    return [
        Result(r["url"], clean(r.get("title")), clean(r.get("snippet") or r.get("description")),
               (r.get("published_at") or "")[:10])
        for r in data.get("results", [])
    ], 0.0  # 100,000 requests a month are free


async def exa(ctx, query, count, since):
    key = ctx.keys.get("exa")
    if not key:
        raise EngineError("no key")
    if ctx.store.month_usd("exa") >= EXA_MONTH_USD:
        raise EngineError("monthly free balance used")
    body = {"query": query, "type": "auto", "numResults": min(count, 10), "contents": {"highlights": True}}
    if since:
        body["startPublishedDate"] = since + "T00:00:00Z"
    data = await _json(ctx, "POST", "https://api.exa.ai/search", json=body, headers={"x-api-key": key})
    return [
        Result(r["url"], clean(r.get("title")), clean(" … ".join(r.get("highlights") or [])),
               (r.get("publishedDate") or "")[:10])
        for r in data.get("results", [])
    ], float((data.get("costDollars") or {}).get("total") or 0.007)


async def octen(ctx, query, count, since):
    key = ctx.keys.get("octen")
    if not key:
        raise EngineError("no key")
    if ctx.store.total_usd("octen") >= OCTEN_TOTAL_USD:
        raise EngineError("free balance used")
    body = {"query": query[:1000], "count": count}
    if since:
        body["start_time"] = since + "T00:00:00Z"
    data = await _json(ctx, "POST", "https://api.octen.ai/search", json=body, headers={"x-api-key": key})
    if data.get("code"):
        raise EngineError(f"code {data['code']}")
    return [
        Result(r["url"], clean(r.get("title")), clean(r.get("highlight")), (r.get("time_published") or "")[:10])
        for r in (data.get("data") or {}).get("results") or []
    ], 0.001


def available(name: str, ctx) -> bool:
    if name in ("exa", "octen"):
        return bool(ctx.keys.get(name))
    if name in ("google", "github"):
        return bool(shutil.which({"google": "gentle-browser", "github": "gh"}[name]))
    return True


def parallel_has_balance(ctx) -> bool:
    return bool(ctx.keys.get("parallel")) and ctx.store.month_usd("parallel") < PARALLEL_MONTH_USD


async def parallel(ctx, query, count, since):
    if parallel_has_balance(ctx):
        # More than 10 results would cost extra.
        settings = {"max_results": min(count, 10)}
        if since:
            settings["source_policy"] = {"after_date": since}
        data = await _json(ctx, "POST", "https://api.parallel.ai/v1/search", headers={"x-api-key": ctx.keys["parallel"]}, json={
            "objective": query, "search_queries": [query], "mode": "fast", "advanced_settings": settings})
        return _parallel_results(data, count, since), 0.001
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "web_search", "arguments": {"objective": query, "search_queries": [query]}}}
    response = await ctx.http.post(
        "https://search.parallel.ai/mcp", json=payload,
        headers={"Accept": "application/json, text/event-stream"},
    )
    if response.status_code != 200:
        raise EngineError(f"HTTP {response.status_code}")
    text = response.text
    if text.lstrip().startswith(("event:", "data:")):
        text = [line[5:] for line in text.splitlines() if line.startswith("data:")][-1]
    message = json.loads(text)
    result = message.get("result") or {}
    if message.get("error") or result.get("isError"):
        raise EngineError("rejected the request")
    return _parallel_results(json.loads(result["content"][0]["text"]), count, since), 0.0


def _parallel_results(data, count, since):
    return [
        Result(r["url"], clean(r.get("title")), clean(" … ".join(r.get("excerpts") or [])),
               (r.get("publish_date") or "")[:10])
        for r in data.get("results", [])[:count]
        if not since or (r.get("publish_date") or "9999") >= since
    ]


async def duckduckgo(ctx, query, count, since):
    response = await ctx.http.post(
        "https://html.duckduckgo.com/html/", data={"q": query}, headers={"User-Agent": "Mozilla/5.0"}
    )
    links = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', response.text, re.S)
    if response.status_code != 200 or not links:
        raise EngineError("blocked or empty")
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', response.text, re.S)
    results = []
    for index, (href, title) in enumerate(links):
        target = parse_qs(urlsplit(html.unescape(href)).query).get("uddg")
        url = target[0] if target else html.unescape(href)
        if "duckduckgo.com/y.js" in url or not url.startswith("http"):
            continue
        results.append(Result(url, clean(title), clean(snippets[index]) if index < len(snippets) else ""))
    return results[:count], 0.0


async def openalex(ctx, query, count, since):
    params = {
        "search": query, "per-page": count,
        "select": "id,title,doi,publication_date,cited_by_count,open_access,abstract_inverted_index",
    }
    if since:
        params["filter"] = f"from_publication_date:{since}"
    if key := ctx.keys.get("openalex"):  # free: a daily allowance of its own instead of one shared by address
        params["api_key"] = key
    data = await _json(ctx, "GET", "https://api.openalex.org/works", params=params)
    results = []
    for work in data.get("results", []):
        words = sorted(
            (position, word)
            for word, positions in (work.get("abstract_inverted_index") or {}).items()
            for position in positions
        )
        results.append(Result(
            work.get("doi") or work["id"], clean(work.get("title")), clean(" ".join(w for _, w in words)),
            work.get("publication_date") or "", citations=work.get("cited_by_count"),
            pdf=(work.get("open_access") or {}).get("oa_url") or "",
        ))
    return results, 0.0


async def arxiv(ctx, query, count, since):
    words = [w for w in re.findall(r"\w[\w-]*", query) if len(w) > 2][:8]
    if not words:
        return [], 0.0
    response = await ctx.http.get("https://export.arxiv.org/api/query", params={
        "search_query": " AND ".join(f"all:{w}" for w in words), "max_results": count, "sortBy": "relevance"})
    if response.status_code != 200:
        raise EngineError(f"HTTP {response.status_code}")
    atom = "{http://www.w3.org/2005/Atom}"
    results = []
    for entry in ET.fromstring(response.text).iter(f"{atom}entry"):
        url = entry.findtext(f"{atom}id", "").replace("http://", "https://")
        date = entry.findtext(f"{atom}published", "")[:10]
        if url and (not since or date >= since):
            results.append(Result(url, clean(entry.findtext(f"{atom}title")),
                                  clean(entry.findtext(f"{atom}summary")), date, pdf=url.replace("/abs/", "/pdf/")))
    return results, 0.0


async def crossref(ctx, query, count, since):
    params = {"query.bibliographic": query, "rows": count}
    if since:
        params["filter"] = f"from-pub-date:{since}"
    data = await _json(ctx, "GET", "https://api.crossref.org/works", params=params)
    results = []
    for work in data["message"]["items"]:
        parts = ((work.get("issued") or {}).get("date-parts") or [[None]])[0]
        date = "-".join(f"{p:02d}" for p in parts if p)
        venue = ", ".join((work.get("container-title") or [])[:1])
        results.append(Result(work["URL"], clean((work.get("title") or [""])[0]),
                              clean(work.get("abstract") or venue), date,
                              citations=work.get("is-referenced-by-count")))
    return results, 0.0


async def europepmc(ctx, query, count, since):
    text = f"({query}) AND FIRST_PDATE:[{since} TO 3000-01-01]" if since else query
    data = await _json(ctx, "GET", "https://www.ebi.ac.uk/europepmc/webservices/rest/search", params={
        "query": text, "format": "json", "pageSize": count, "resultType": "core"})
    results = []
    for work in data["resultList"]["result"]:
        url = f"https://doi.org/{work['doi']}" if work.get("doi") else \
            f"https://europepmc.org/article/{work['source']}/{work['id']}"
        results.append(Result(url, clean(work.get("title")), clean(work.get("abstractText")),
                              work.get("firstPublicationDate") or "", citations=work.get("citedByCount")))
    return results, 0.0


async def _run(*command, timeout=25) -> str:
    process = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError:
        process.kill()
        raise EngineError("timed out") from None
    if process.returncode:
        raise EngineError(f"{os.path.basename(command[0])} failed")
    return output.decode(errors="replace")


async def github(ctx, query, count, since):
    if not shutil.which("gh"):
        raise EngineError("gh is not installed")
    words = [w for w in re.findall(r"[\w./-]+", query)][:6]
    search = " ".join(words) + (f" pushed:>={since}" if since else "")
    data = json.loads(await _run(
        "gh", "api", "-X", "GET", "search/repositories", "-f", f"q={search}", "-F", f"per_page={count}"))
    return [
        Result(r["html_url"], r["full_name"], clean(
            f"{r.get('description') or ''} | licence: {(r.get('license') or {}).get('spdx_id') or 'none stated'}"
            f" | stars: {r['stargazers_count']} | last push: {r['pushed_at'][:10]}"
            f"{' | ARCHIVED' if r.get('archived') else ''}"), r["pushed_at"][:10])
        for r in data.get("items", [])
    ], 0.0


GOOGLE_JS = (
    "({captcha: location.pathname.startsWith('/sorry') || !!document.querySelector('#captcha-form'),"
    " rows: [...document.querySelectorAll('a h3')].slice(0, 12).map(h => ({t: h.innerText,"
    " u: h.closest('a').href, s: ((h.closest('[data-hveid]') || h.closest('a').parentElement).innerText || '')"
    ".replace('Resultados web', '').replace(h.innerText, '').slice(0, 500)}))})"
)


async def google(ctx, query, count, since):
    """Google in the app's browser, with its account-free profile."""
    if not shutil.which("gentle-browser"):
        raise EngineError("needs the Gentle Shell app")
    if ctx.store.count_since("google", DAY) >= GOOGLE_PER_DAY:
        raise EngineError(f"daily limit of {GOOGLE_PER_DAY} reached")
    if ctx.store.get("google-captcha", DAY):
        raise EngineError("paused for a day after a captcha")
    url = f"https://www.google.com/search?q={quote(query + (f' after:{since}' if since else ''))}"
    tab = f"infobueso-{uuid.uuid4().hex[:8]}"
    try:
        await _run("gentle-browser", "open", url, "--name", tab, "--hidden")
        page = None
        for _ in range(8):
            await asyncio.sleep(1)
            page = json.loads(await _run("gentle-browser", "eval", tab, GOOGLE_JS)).get("ok")
            if page and (page["captcha"] or page["rows"]):
                break
    finally:
        try:
            await _run("gentle-browser", "close", tab)
        except EngineError:
            pass
    if page and page["captcha"]:
        ctx.store.put("google-captcha", True)
        raise EngineError("asked for a captcha; paused for a day")
    if not page or not page["rows"]:
        raise EngineError("no results could be read")

    async def resolve(row):
        link = row["u"]
        if urlsplit(link).netloc.endswith("google.com") and urlsplit(link).path in ("/goto", "/url"):
            direct = parse_qs(urlsplit(link).query).get("q")
            if direct:
                link = unquote(direct[0])
            else:
                try:
                    reply = await ctx.http.get(link, follow_redirects=False)
                    link = reply.headers.get("location") or link
                except httpx.HTTPError:
                    pass
        return Result(link, clean(row["t"]), clean(row["s"]))

    return list(await asyncio.gather(*(resolve(r) for r in page["rows"][:count]))), 0.0


ENGINES = {
    "keenable": keenable, "exa": exa, "parallel": parallel, "octen": octen, "duckduckgo": duckduckgo,
    "openalex": openalex, "arxiv": arxiv, "crossref": crossref, "europepmc": europepmc,
    "github": github, "google": google,
}


async def search(ctx: Context, engine: str, query: str, count: int = 10, since: str = "",
                 max_age: float = DAY, timeout: float = 20) -> tuple[list[Result], str]:
    """Run one engine with cache, time limit and ledger. Returns (results, error)."""
    key = json.dumps([engine, " ".join(query.lower().split()), count, since], ensure_ascii=False)
    if (cached := ctx.store.get(key, max_age)) is not None:
        return [Result(**row) for row in cached], ""
    start, usd, error, results = time.monotonic(), 0.0, "", []
    try:
        limit = 45 if engine == "google" else timeout
        results, usd = await asyncio.wait_for(ENGINES[engine](ctx, query, count, since), limit)
    except EngineError as problem:
        error = str(problem)
    except (TimeoutError, httpx.TimeoutException):
        error = "timed out"
    except httpx.HTTPError as problem:
        error = f"network error ({type(problem).__name__})"
    except (KeyError, IndexError, TypeError, ValueError, ET.ParseError) as problem:
        error = f"unexpected response ({type(problem).__name__})"
    ctx.store.log(engine, not error, time.monotonic() - start, usd)
    results = [r for r in results if r.url and r.title]
    for result in results:
        if len(re.findall(r"\w", result.title)) < 4:  # broken PDF titles
            result.title = result.url.rsplit("/", 1)[-1][:120] or result.url
        result.engine = engine
        result.engines = [engine]
    if results:
        ctx.store.put(key, [asdict(r) for r in results])
    return results, error


def since_date(recency: str) -> str:
    days = {"day": 1, "week": 7, "month": 31, "year": 366}.get(recency)
    if not days:
        return recency
    return (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
