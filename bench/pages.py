"""How many result pages cannot be read, and would a real browser read them?

    uv run --with playwright python bench/pages.py [how many]

Takes the top results stored by earlier benchmark runs. The browser is the one step Crawl4AI would add.
"""

import asyncio
import glob
import json
import os
import random
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import httpx

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "src"))

from infobueso import reader  # noqa: E402
from infobueso.engines import AGENT, Context, search  # noqa: E402
from infobueso.store import Store, load_keys  # noqa: E402

# Topics with many script-driven pages, missing from the question sets.
EXTRA = [
    "bakery Lisbon opening hours address", "best restaurants Mexico City prices menu",
    "hotel Rome city centre price per night", "graduate software engineer internship London 2026",
    "remote junior data analyst jobs Latin America", "master scholarship international students 2026",
    "Lenovo ThinkPad price", "Chatwoot pricing plans", "best CRM for restaurants pricing", "car rental Madrid airport price",
]
WALL = re.compile(r"captcha|enable javascript|access denied|verify you are human|just a moment|habilit\w+ javascript", re.I)
TOP = 4


def stored() -> set[str]:
    urls = set()
    for name in glob.glob(str(HERE / "results" / "*.db")):
        for key, value in sqlite3.connect(name).execute("SELECT key, value FROM cache WHERE key LIKE '[%'"):
            if json.loads(key)[0] in ("keenable", "exa", "parallel", "google"):
                urls.update(row["pdf"] or row["url"] for row in json.loads(value)[:TOP])
    return urls


async def render(browser, url: str) -> str:
    page = await browser.new_page(user_agent=reader.BROWSER_AGENT, locale="es-PE")
    try:
        await page.goto(url, timeout=20000, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)
        html = await page.content()
        return await asyncio.to_thread(reader._html_text, html.encode(), url)
    except Exception as problem:  # noqa: BLE001 - any browser failure counts as unread
        return f"!{type(problem).__name__}"
    finally:
        await page.close()


def usable(text: str) -> bool:
    return len(text) >= reader.MIN_TEXT and not (len(text) < 1500 and WALL.search(text))


async def main() -> None:
    from playwright.async_api import async_playwright

    amount = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": AGENT}) as http:
        context = Context(http, load_keys(), Store(Path(tempfile.mkdtemp()) / "pages.db"))
        extra = []
        for query in EXTRA:
            results, _ = await search(context, "keenable", query)
            extra += [r.url for r in results[:TOP]]
        urls = sorted(stored() - set(extra))
        random.Random(7).shuffle(urls)
        urls = extra + urls[: amount - len(extra)]
        gate = asyncio.Semaphore(6)

        async def check(url):
            async with gate:
                try:
                    local = await asyncio.wait_for(reader._local(http, url), 10)
                    error = "" if usable(local) else "too little text"
                except Exception as problem:  # noqa: BLE001
                    local, error = "", str(problem)[:60] or type(problem).__name__
                if not error:
                    return dict(url=url, how="local", error="")
                try:
                    remote = await reader._remote(context, url)
                except Exception:  # noqa: BLE001
                    remote = ""
                return dict(url=url, how="keenable" if usable(remote) else "failed", error=error)

        rows = await asyncio.gather(*(check(url) for url in urls))
        failed = [row for row in rows if row["how"] == "failed"]
        async with async_playwright() as play:
            browser = await play.chromium.launch(executable_path=os.environ.get("CHROMIUM") or play.chromium.executable_path)
            for row in failed:
                if await reader.is_public(row["url"]):
                    text = await render(browser, row["url"])
                    row["browser"], row["sample"] = usable(text), text[:100]
            await browser.close()
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "pages.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(rows), "pages:", dict(Counter(row["how"] for row in rows)))
    print("read only by a browser:", sum(bool(row.get("browser")) for row in failed))
    for row in failed:
        print(" ", "BROWSER" if row.get("browser") else "no     ", urlsplit(row["url"]).netloc, "|", row["error"][:60])


asyncio.run(main())
