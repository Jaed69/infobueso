"""Turn a page or PDF into clean text: local extraction first, Keenable's reader as fallback."""

import asyncio
import io
import logging
import ipaddress
import re
import socket
import time
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura
from pypdf import PdfReader

from .engines import AGENT
from .store import DAY

logging.getLogger("pypdf").setLevel(logging.CRITICAL)
logging.getLogger("trafilatura").setLevel(logging.CRITICAL)

MAX_BYTES = 15_000_000
MIN_TEXT = 400
PDF_SECONDS = 5
CUT = "[long document: only the beginning was read]"
BROWSER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/140 Safari/537.36"


async def is_public(url: str) -> bool:
    """Search results are untrusted: never let one reach this computer or its network."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        found = await asyncio.get_running_loop().getaddrinfo(parts.hostname, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    return all(ipaddress.ip_address(item[4][0].split("%")[0]).is_global for item in found)


def _pdf_text(data: bytes) -> str:
    # A thread cannot be cancelled, so the parser watches its own clock.
    limit, parts = time.monotonic() + PDF_SECONDS, []
    for page in PdfReader(io.BytesIO(data)).pages:
        parts.append(page.extract_text() or "")
        if time.monotonic() > limit:
            parts.append(CUT)
            break
    return "\n\n".join(parts)


def _html_text(data: bytes, url: str) -> str:
    return trafilatura.extract(
        data, url=url, output_format="markdown", include_links=False, include_tables=True, favor_recall=True
    ) or ""


async def _download(http: httpx.AsyncClient, url: str) -> tuple[bytes, str, str]:
    for _ in range(6):
        if not await is_public(url):
            raise ValueError("address not allowed")
        # Wikimedia asks programs to say who they are, and refuses them when they look like a browser.
        wiki = re.search(r"(^|\.)(wikipedia|wikimedia|wikidata)\.org$", urlsplit(url).hostname or "")
        async with http.stream(
            "GET", url, headers={"User-Agent": AGENT if wiki else BROWSER_AGENT, "Accept-Language": "es,en;q=0.8"},
            follow_redirects=False,
        ) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["location"])
                continue
            response.raise_for_status()
            data = b""
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    raise ValueError("page too large")
            return data, response.headers.get("content-type", ""), url
    raise ValueError("too many redirects")


async def _local(http, url: str) -> str:
    github = re.fullmatch(r"https?://github\.com/([\w.-]+/[\w.-]+)/?", url)
    if github:
        try:
            data, _, _ = await _download(http, f"https://raw.githubusercontent.com/{github[1]}/HEAD/README.md")
            return data.decode(errors="replace")
        except (httpx.HTTPError, ValueError):
            pass
    data, kind, final = await _download(http, url)
    if "pdf" in kind or data[:5] == b"%PDF-":
        return await asyncio.to_thread(_pdf_text, data)
    if "html" in kind or not kind:
        return await asyncio.to_thread(_html_text, data, final)
    if kind.startswith("text/") or "json" in kind or "xml" in kind:
        return data.decode(errors="replace")
    raise ValueError(f"unsupported type {kind.split(';')[0]}")


async def _remote(ctx, url: str) -> str:
    key = ctx.keys.get("keenable")
    if not key:
        raise ValueError("no fallback reader")
    response = await ctx.http.post(
        "https://api.keenable.ai/v1/fetch", json={"urls": [url]}, headers={"X-API-Key": key}, timeout=15
    )
    response.raise_for_status()
    entry = (response.json().get("results") or [{}])[0]
    content = entry.get("content")
    if isinstance(content, dict):
        content = content.get("markdown") or content.get("text")
    if not content:
        raise ValueError("fallback reader could not open it")
    return content


async def read(ctx, url: str, max_age: float = 7 * DAY) -> tuple[str, str]:
    """Return (text, error)."""
    cached = ctx.store.get(f"page:{url}", max_age)
    if cached is not None:
        return cached, ""
    text, error = "", ""
    try:
        text = await asyncio.wait_for(_local(ctx.http, url), 10)
    except Exception as problem:  # noqa: BLE001 - parsers raise many types; any failure means "try the fallback"
        error = str(problem)[:120] or type(problem).__name__
    if len(text) < MIN_TEXT and error != "address not allowed":
        try:
            remote = await _remote(ctx, url)
            if len(remote) > len(text):
                text = remote
        except (httpx.HTTPError, ValueError, KeyError) as problem:
            error = error or str(problem)[:120]
    text = text.strip()
    if text:
        if not text.endswith(CUT):  # a partial document is not kept
            ctx.store.put(f"page:{url}", text)
        return text, ""
    return "", error or "no readable text"
