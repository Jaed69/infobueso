"""`infobueso --doctor`: try every source once and say how to fix what does not work."""

import asyncio

import httpx

from .engines import AGENT, ENGINES, Context, available, search
from .store import NAMES, Store, load_keys

SETUP = "add a free key with `infobueso --setup`"
FIX = {
    "keenable": SETUP, "parallel": SETUP, "exa": SETUP, "octen": SETUP, "openalex": SETUP,
    "github": "install GitHub's `gh` and run `gh auth login`",
    "google": "only inside the Gentle Shell app",
    "duckduckgo": "it often blocks programs; it is only a last resort",
}
USE = {"keenable": "main engine", "parallel": "second engine", "exa": "backup", "octen": "backup", "duckduckgo": "backup"}


async def check(look=search) -> tuple[list[str], bool]:
    """Lines to print, and whether a general web engine works."""
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": AGENT}) as http:
        context = Context(http, load_keys(), Store())

        async def one(name):
            if name == "google" or not available(name, context):
                return None  # Google is limited to a few searches a day: never spend one on a check
            return await look(context, name, "customer satisfaction", 3, "", 0)

        answers = await asyncio.gather(*(one(name) for name in ENGINES))
    lines, works = [], False
    for name, answer in zip(ENGINES, answers):
        key = " with key" if name in context.keys else " without key" if name in NAMES else ""
        use = USE.get(name, "special topics")
        if answer is None:
            ready = name == "google" and available(name, context)
            state = "ready, not tried" if ready else f"off: {FIX.get(name, 'not available')}"
        elif answer[0]:
            state, works = "ok", works or name in USE
        else:
            fix = "check the key and its balance" if name in context.keys else FIX.get(name, "try again later")
            state = f"FAILED ({answer[1] or 'no results'}): {fix}"
        lines.append(f"{name:11} {use + key:28} {state}")
    return lines, works


def doctor() -> int:
    lines, works = asyncio.run(check())
    print("\n".join(lines))
    print("\nReady to search." if works else "\nNo general engine works: check the connection.")
    return 0 if works else 1
