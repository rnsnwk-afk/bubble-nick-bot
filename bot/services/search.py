"""Search for free usernames: plan candidates, spend one search (daily allowance, then bonus), check, report.
Shared by the chat handlers and the Mini App API."""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from bot.config import Config
from bot.db import Database
from bot.services.checker import Checker, CheckerBusy
from bot.services.names import beautiful, from_mask, generate, mask_problem, normalize

LABELS = {"6": "6 символов", "5": "5 символов", "word": "по слову", "mask": "по маске"}
PREMIUM_KINDS = {"5", "mask"}
FRAGMENT_MAX = 10


class SearchError(Exception):
    def __init__(self, code: str, detail: str = "", retry_in: int = 0) -> None:
        super().__init__(code)
        self.code, self.detail, self.retry_in = code, detail, retry_in


class Searcher:
    def __init__(self, db: Database, cfg: Config, checker: Checker) -> None:
        self.db, self.cfg, self.checker = db, cfg, checker

    def limits(self, premium: bool) -> dict:
        c = self.cfg
        return {"searches": c.premium_searches if premium else c.free_searches,
                "batch": c.premium_batch if premium else c.free_batch,
                "watch": c.premium_watch if premium else c.free_watch,
                "checks": c.premium_daily if premium else c.free_daily}

    async def quota(self, user) -> dict:
        premium = self.db.is_premium(user)
        lim = self.limits(premium)
        used = await self.db.searches_today(user["user_id"])
        return {"premium": premium, "premium_until": user["premium_until"] if premium else 0,
                "left_today": max(0, lim["searches"] - used), "per_day": lim["searches"], "bonus": user["bonus"]}

    def candidates(self, kind: str, arg: str, premium: bool, batch: int) -> list[str]:
        if kind == "6":
            return beautiful(6, batch)
        if kind == "5":
            return beautiful(5, batch)
        if kind == "mask":
            reason = mask_problem(arg)
            if reason:
                raise SearchError("bad_mask", reason)
            return from_mask(arg, batch)
        if kind == "word":
            word = normalize(arg)[:24]
            names = [n for n in generate("word", batch * 2, word=word) if premium or len(n) >= 6][:batch]
            if not names:
                raise SearchError("bad_word")
            return names
        raise SearchError("bad_kind")

    async def run(self, uid: int, kind: str, arg: str = "",
                  on_progress: Callable[[int, int, int], Awaitable[None]] | None = None) -> dict:
        user = await self.db.get_user(uid)
        premium = self.db.is_premium(user)
        if kind in PREMIUM_KINDS and not premium:
            raise SearchError("premium")
        lim = self.limits(premium)
        names = self.candidates(kind, arg, premium, lim["batch"])     # validate before spending anything
        source = await self.db.take_search(uid, lim["searches"])
        if not source:
            raise SearchError("limit")
        results: dict[str, str] = {}
        failed, retry = 0, 0

        async def one(name: str):
            try:
                return name, (await self.checker.check(name, priority=1))[0], 0
            except CheckerBusy as e:
                return name, None, e.retry_in
            except Exception:
                return name, None, 0

        for fut in asyncio.as_completed([one(n) for n in names]):
            name, status, r = await fut
            if status is None:
                failed, retry = failed + 1, max(retry, r)
            else:
                results[name] = status
            if on_progress:
                await on_progress(len(results) + failed, len(names), sum(1 for s in results.values() if s == "free"))
        if not results:                                       # nothing checked at all: don't charge the search
            await self.db.refund_search(uid, source)
            raise SearchError("busy", retry_in=retry)
        label = LABELS[kind] + (f" «{arg}»" if arg else "")
        return {"free": [n for n in names if results.get(n) == "free"],
                # short names Telegram sells via Fragment: not free, but can be bought right away
                "fragment": [n for n in names if results.get(n) == "fragment"][:FRAGMENT_MAX],
                "checked": len(results), "failed": failed,
                "total": len(names), "label": label, "source": source}
