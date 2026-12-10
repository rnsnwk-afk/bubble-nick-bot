"""One queue for every check, so the dedicated checker account is never hammered.

Authoritative check: MTProto `account.checkUsername` (what Telegram itself uses when you change your name):
  True → free · False → taken · USERNAME_PURCHASE_AVAILABLE → sold on Fragment · USERNAME_INVALID → not allowed.
FLOOD_WAIT pauses the whole queue for the time Telegram asks; a daily cap protects the account further.
Identical names waiting in the queue share one request, and fresh results come from the cache.
"""
from __future__ import annotations

import asyncio
import hashlib
import itertools
import logging
import time
from datetime import date

from bot.db import Database
from bot.services.names import is_valid

log = logging.getLogger(__name__)
STATUSES = ("free", "taken", "fragment", "invalid")


class Flood(Exception):
    def __init__(self, seconds: int) -> None:
        super().__init__(f"flood wait {seconds}s")
        self.seconds = seconds


class CheckerBusy(Exception):
    """Daily cap reached or every checker account is in a long FLOOD_WAIT: try later."""
    def __init__(self, reason: str, retry_in: int = 0) -> None:
        super().__init__(reason)
        self.retry_in = retry_in


class DemoBackend:
    name = "demo"

    async def start(self) -> None:
        pass

    async def check(self, name: str) -> str:
        await asyncio.sleep(0.01)
        h = int(hashlib.sha256(name.encode()).hexdigest(), 16)
        if len(name) <= 5:
            return "fragment" if h % 3 == 0 else "taken"
        if any(w in name for w in ("telegram", "durov", "admin", "official", "support")):
            return "taken"
        return ("free", "free", "taken", "free", "fragment", "free", "taken")[h % 7] if len(name) < 9 else \
            ("free", "free", "free", "taken")[h % 4]

    async def stop(self) -> None:
        pass


class TelegramBackend:
    name = "telegram"

    def __init__(self, session: str, api_id: int, api_hash: str) -> None:
        self.session, self.api_id, self.api_hash = session, api_id, api_hash
        self.client = None

    async def start(self) -> None:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        sess = StringSession(self.session) if len(self.session) > 100 else self.session
        self.client = TelegramClient(sess, self.api_id, self.api_hash)
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("checker session is not authorized: run tools/login.py")

    async def check(self, name: str) -> str:
        from telethon import errors, functions
        try:
            return "free" if await self.client(functions.account.CheckUsernameRequest(username=name)) else "taken"
        except errors.UsernamePurchaseAvailableError:
            return "fragment"
        except errors.UsernameInvalidError:
            return "invalid"
        except errors.FloodWaitError as e:
            raise Flood(int(e.seconds)) from e

    async def stop(self) -> None:
        if self.client:
            await self.client.disconnect()


class Checker:
    MAX_WAIT = 90               # if every account is paused longer than this, fail fast instead of hanging

    def __init__(self, db: Database, backend, delay: float, daily_cap: int, cache_sec: int, prefilter=None) -> None:
        self.db = db
        self.backends = list(backend) if isinstance(backend, (list, tuple)) else [backend]
        self.backend = self.backends[0]
        self.pause: dict[int, float] = {i: 0.0 for i in range(len(self.backends))}
        self.prefilter = prefilter          # async name -> "taken" | None (public t.me page), saves account checks
        self.prefiltered = 0
        self.delay, self.daily_cap, self.cache_sec = delay, daily_cap, cache_sec
        self.queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
        self._seq = itertools.count()
        self._pending: dict[str, asyncio.Future] = {}
        self._day, self._done_today = date.today(), 0
        self._task: asyncio.Task | None = None

    @property
    def paused_until(self) -> float:
        """When the first account becomes usable again."""
        return min(self.pause.values())

    @property
    def name(self) -> str:
        return self.backend.name

    @property
    def waiting(self) -> int:
        return len(self._pending)

    def eta(self, extra: int = 0) -> int:
        """Rough seconds until `extra` more names would be done."""
        pause = max(0.0, self.paused_until - time.time())
        return int(pause + (self.waiting + extra) * self.delay)

    async def start(self) -> None:
        for b in self.backends:
            await b.start()
        self._task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        for b in self.backends:
            await b.stop()

    async def check(self, name: str, priority: int = 1, max_age: int | None = None) -> tuple[str, bool]:
        """(status, from_cache). priority: 0 = interactive, 1 = lists, 2 = background watch."""
        if not is_valid(name):
            return "invalid", True
        row = await self.db.cached(name, self.cache_sec if max_age is None else max_age)
        if row:
            return row["status"], True
        if self.prefilter and await self.prefilter(name) == "taken":   # public chat/user: taken, no account needed
            self.prefiltered += 1
            await self.db.save_check(name, "taken")
            return "taken", False
        fut = self._pending.get(name)
        if fut is None:
            wait = self.paused_until - time.time()
            if wait > self.MAX_WAIT:
                raise CheckerBusy("all checkers paused", int(wait))
            fut = asyncio.get_running_loop().create_future()
            self._pending[name] = fut
            await self.queue.put((priority, next(self._seq), name))
        return await asyncio.shield(fut), False

    async def _worker(self) -> None:
        while True:
            _, _, name = await self.queue.get()
            fut = self._pending.get(name)
            if fut is None or fut.done():
                continue
            if date.today() != self._day:
                self._day, self._done_today = date.today(), 0
            if self._done_today >= self.daily_cap:
                self._fail(name, CheckerBusy("daily cap"))
                continue
            idx = min(self.pause, key=self.pause.get)                      # the account that's free soonest
            wait = self.pause[idx] - time.time()
            if wait > self.MAX_WAIT:
                self._fail_all(CheckerBusy("all checkers paused", int(wait)))
                continue
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                status = await self.backends[idx].check(name)
            except Flood as e:
                log.warning("FLOOD_WAIT %ss on checker #%d", e.seconds, idx)
                self.pause[idx] = time.time() + e.seconds + 1
                await self.queue.put((0, next(self._seq), name))             # retry on another account first
                continue
            except Exception as e:
                log.exception("check %s failed", name)
                self._fail(name, e)
                await asyncio.sleep(self.delay)
                continue
            self._done_today += 1
            await self.db.save_check(name, status)
            fut = self._pending.pop(name, None)
            if fut and not fut.done():
                fut.set_result(status)
            await asyncio.sleep(self.delay)

    def _fail(self, name: str, exc: Exception) -> None:
        fut = self._pending.pop(name, None)
        if fut and not fut.done():
            fut.set_exception(exc)

    def _fail_all(self, exc: Exception) -> None:
        for name in list(self._pending):
            self._fail(name, exc)


def build_backend(cfg):
    """CHECKER_SESSION may list several sessions separated by commas: a pool of checker accounts."""
    if cfg.checker_session and cfg.checker_api_id and cfg.checker_api_hash:
        return [TelegramBackend(s.strip(), cfg.checker_api_id, cfg.checker_api_hash)
                for s in cfg.checker_session.split(",") if s.strip()]
    return [DemoBackend()]
