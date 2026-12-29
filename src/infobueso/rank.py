"""Merge result lists and pick the passages that answer the question."""

import math
import re
import unicodedata
from collections import Counter
from urllib.parse import parse_qsl, urlencode, urlsplit

from .engines import Result

RRF_K = 60
PER_SITE = 3
OFFICIAL_BONUS = 1.15
STOP = set(
    "the a an of for and or to in on is are be with by from as at how what which who when why does do can vs best"
    " de la el los las un una y o en con por para del al que es son como cual cuál qué cómo se su más sin sobre".split()
)
OFFICIAL = {
    "law": r"(\.gob\.pe|\.gov|\.gov\.\w+|\.gob\.\w+|europa\.eu|elperuano\.pe|\.oit\.org|\.ilo\.org)$",
    "academic": r"(doi\.org|arxiv\.org|aclanthology\.org|\.edu|\.ac\.\w+|nature\.com|acm\.org|ieee\.org|nih\.gov)$",
    "health": r"(doi\.org|nih\.gov|who\.int|cochrane\w*\.\w+|europepmc\.org|\.gob\.pe|\.gov|\.edu)$",
    "code": r"(^|\.)(github\.com|readthedocs\.io|python\.org|mozilla\.org)$|^(docs|developers?|api)\.",
}


def canonical(url: str) -> str:
    """One key for the same document across engines."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.").removeprefix("m.")
    path = re.sub(r"/+$", "", parts.path)
    if host.endswith("arxiv.org") or host == "alphaxiv.org":
        if match := re.search(r"(\d{4}\.\d{4,5})", path):
            return f"arxiv:{match[1]}"
    if host == "doi.org":
        if match := re.search(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", path, re.I):
            return f"arxiv:{match[1]}"
        return f"doi:{path.strip('/').lower()}"
    if match := re.search(r"/(10\.\d{4,9}/[^?#]+)", path):
        return f"doi:{match[1].lower()}"
    query = [(k, v) for k, v in parse_qsl(parts.query)
             if not re.match(r"utm_|fbclid|gclid|ref$|ref_|source$|hl$|lang$", k)]
    return f"{host}{path}" + (f"?{urlencode(sorted(query))}" if query else "")


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return [w for w in re.findall(r"[a-z0-9]+", text) if len(w) > 1 and w not in STOP]


def _title_key(title: str) -> str:
    return " ".join(words(title))


# Topic indexes match words more loosely than web engines, so they add papers without displacing the web.
SPECIAL_WEIGHT = 0.6
SPECIAL = {"openalex", "arxiv", "crossref", "europepmc", "github"}


def fuse(lists: list[list[Result]], topic: str = "general", keep: int = 10) -> list[Result]:
    """Reciprocal Rank Fusion, a small bonus for primary sources, and a cap per site."""
    merged: dict[str, Result] = {}
    scores: Counter = Counter()
    titles: dict[str, str] = {}
    official = re.compile(OFFICIAL[topic]) if topic in OFFICIAL else None
    for results in lists:
        seen = set()
        for rank, result in enumerate(results, 1):
            key = canonical(result.url)
            title = _title_key(result.title)
            if len(title) > 40:  # the same paper under a DOI, a preprint and a publisher page
                key = titles.setdefault(title, key)
            if key in seen:
                continue
            seen.add(key)
            scores[key] += (SPECIAL_WEIGHT if result.engine in SPECIAL else 1) / (RRF_K + rank)
            if key not in merged:
                merged[key] = result
            else:
                kept = merged[key]
                if len(result.snippet) > len(kept.snippet):
                    kept.snippet = result.snippet
                kept.date = kept.date or result.date
                kept.pdf = kept.pdf or result.pdf
                kept.citations = kept.citations if kept.citations is not None else result.citations
                kept.engines = list(dict.fromkeys(kept.engines + result.engines))
    if official:
        for key, result in merged.items():
            if official.search((urlsplit(result.url).hostname or "").removeprefix("www.")):
                scores[key] *= OFFICIAL_BONUS
    sites: Counter = Counter()
    ordered, extra = [], []
    for key, _ in scores.most_common():
        site = (urlsplit(merged[key].url).hostname or "").removeprefix("www.")
        sites[site] += 1
        (ordered if sites[site] <= PER_SITE or site in ("doi.org", "github.com") else extra).append(merged[key])
    return (ordered + extra)[:keep]


def coverage(question: str, results: list[Result], top: int = 3) -> float:
    """Share of the question's words found together in one of the best results."""
    wanted = set(words(question))
    if not wanted or not results:
        return 0.0
    return max(len(wanted & set(words(f"{r.title} {r.snippet} {r.url}"))) / len(wanted) for r in results[:top])


def _chunks(text: str, size: int = 900) -> list[str]:
    chunks, current = [], ""
    for block in re.split(r"\n\s*\n|\n(?=#)", text):
        block = block.strip()
        while len(block) > size * 1.5:
            cut = block.rfind(". ", 0, size) + 1 or block.rfind(" ", 0, size) + 1 or size
            chunks.append(block[:cut].strip())
            block = block[cut:].strip()
        if len(current) + len(block) > size and current:
            chunks.append(current)
            current = ""
        current = f"{current}\n{block}".strip()
    if current:
        chunks.append(current)
    return chunks


def passages(question: str, text: str, budget: int = 3500) -> str:
    """The parts of a page that match the question (BM25), in reading order."""
    if len(text) <= budget:
        return text
    chunks = _chunks(text)
    bags = [Counter(words(c)) for c in chunks]
    average = sum(sum(b.values()) for b in bags) / len(bags) or 1
    scores = [0.0] * len(chunks)
    for term in set(words(question)):
        found = sum(term in b for b in bags)
        if not found:
            continue
        idf = math.log(1 + (len(bags) - found + 0.5) / (found + 0.5))
        for index, bag in enumerate(bags):
            tf = bag[term]
            scores[index] += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * sum(bag.values()) / average))
    chosen, used = [], 0
    for index in sorted(range(len(chunks)), key=lambda i: -scores[i]):
        if used and used + len(chunks[index]) > budget:
            continue
        chosen.append(index)
        used += len(chunks[index])
        if used >= budget * 0.85:
            break
    note = text[text.rindex("\n"):] if text.endswith("only the beginning was read]") else ""
    return "\n[…]\n".join(chunks[i] for i in sorted(chosen))[: budget + 1000] + note
