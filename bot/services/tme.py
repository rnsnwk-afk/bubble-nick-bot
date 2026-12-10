"""Who holds a taken name, from the public t.me page (no account involved). Best effort only:
used to say "taken by the channel «X», 12 345 subscribers", never to decide availability."""
from __future__ import annotations

import html
import re

import aiohttp

_TITLE = re.compile(r'<meta property="og:title" content="([^"]*)"')
_EXTRA = re.compile(r'<div class="tgme_page_extra">\s*(.*?)\s*</div>', re.S)


def parse(page: str) -> dict | None:
    t = _TITLE.search(page)
    title = html.unescape(t.group(1)).strip() if t else ""
    if not title or title.startswith("Telegram: Contact @"):
        return None
    extra = _EXTRA.search(page)
    extra_text = html.unescape(re.sub(r"<[^>]+>", "", extra.group(1))).strip() if extra else ""
    low = extra_text.lower()
    kind = "channel" if "subscriber" in low else "group" if ("member" in low or "online" in low) else "user"
    return {"title": title[:60], "kind": kind, "extra": extra_text[:60]}


async def owner(name: str) -> dict | None:
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8),
                                         headers={"User-Agent": "Mozilla/5.0"}) as s:
            async with s.get(f"https://t.me/{name}") as r:
                return parse(await r.text()) if r.status == 200 else None
    except Exception:
        return None


async def prefilter(name: str) -> str | None:
    """'taken' when the public page shows a chat or a user; None = unknown, ask the checker account."""
    return "taken" if await owner(name) else None
