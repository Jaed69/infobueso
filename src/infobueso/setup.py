"""`infobueso --setup`: ask for free API keys with hidden input."""

import getpass

from .store import load_keys, save_keys

SERVICES = [
    ("keenable", "https://app.keenable.ai/login", "main engine; works without a key, a free one raises the limits"),
    ("parallel", "https://platform.parallel.ai/", "second engine; works without a key, but gets rate limited"),
    ("exa", "https://dashboard.exa.ai/api-keys", "backup engine"),
    ("octen", "https://octen.ai/platform", "backup engine"),
    ("openalex", "https://openalex.org/settings/api", "papers; works without a key, a free one raises the limits"),
]


def setup() -> None:
    print("Every key is optional. Paste it and press Enter (nothing is shown), or press Enter to skip.\n")
    current, new = load_keys(), {}
    for name, url, use in SERVICES:
        print(f"{name}{' (saved)' if name in current else ''}: {use}\n  {url}")
        key = getpass.getpass("  Key: ").strip()
        if not key:
            continue
        if not key.isascii() or not key.isprintable() or " " in key or key[0] in "$!":
            print("  That does not look like a key; not saved.")
            continue
        new[name] = key
    if new:
        print(f"\nSaved {', '.join(new)} in {save_keys(new)}")
    else:
        print("\nNothing changed.")
