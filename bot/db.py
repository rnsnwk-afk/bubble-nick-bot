"""SQLite: users, per-user daily limits (atomic), the check cache, watch list, Premium orders."""
from __future__ import annotations

import asyncio
import secrets
import time
from datetime import date

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id        INTEGER PRIMARY KEY,
    username       TEXT,
    first_name     TEXT,
    created_at     INTEGER NOT NULL,
    premium_until  INTEGER NOT NULL DEFAULT 0,
    bonus          INTEGER NOT NULL DEFAULT 0,     -- extra searches (referrals, packs), never expire
    ref_by         INTEGER,
    ref_counted    INTEGER NOT NULL DEFAULT 0,
    refs           INTEGER NOT NULL DEFAULT 0,     -- confirmed friends
    subscribed_at  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS usage (
    user_id  INTEGER NOT NULL,
    day      TEXT NOT NULL,
    n        INTEGER NOT NULL DEFAULT 0,           -- single checks
    s        INTEGER NOT NULL DEFAULT 0,           -- searches
    PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS checks (
    name        TEXT PRIMARY KEY,
    status      TEXT NOT NULL,        -- free | taken | fragment | invalid
    checked_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS watch (
    user_id      INTEGER NOT NULL,
    name         TEXT NOT NULL,
    last_status  TEXT,
    added_at     INTEGER NOT NULL,
    checked_at   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, name)
);
CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    plan_id     TEXT NOT NULL,
    days        INTEGER NOT NULL,
    searches    INTEGER NOT NULL DEFAULT 0,
    stars       INTEGER NOT NULL,
    token       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    charge_id   TEXT,
    created_at  INTEGER NOT NULL,
    paid_at     INTEGER
);
"""


def now() -> int:
    return int(time.time())


def today() -> str:
    return date.today().isoformat()


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self.conn: aiosqlite.Connection | None = None
        self.lock = asyncio.Lock()

    async def connect(self) -> None:
        self.conn = await aiosqlite.connect(self.path, isolation_level=None)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.executescript(SCHEMA)
        for table, col, ddl in (("users", "bonus", "INTEGER NOT NULL DEFAULT 0"), ("users", "ref_by", "INTEGER"),
                                ("users", "ref_counted", "INTEGER NOT NULL DEFAULT 0"),
                                ("users", "refs", "INTEGER NOT NULL DEFAULT 0"),
                                ("users", "subscribed_at", "INTEGER NOT NULL DEFAULT 0"),
                                ("usage", "s", "INTEGER NOT NULL DEFAULT 0"),
                                ("orders", "searches", "INTEGER NOT NULL DEFAULT 0")):
            cols = {r[1] for r in await (await self.conn.execute(f"PRAGMA table_info({table})")).fetchall()}
            if col not in cols:
                await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()
            self.conn = None

    async def _exec(self, sql: str, args: tuple = ()):
        async with self.lock:
            return await self.conn.execute(sql, args)

    async def _all(self, sql: str, args: tuple = ()):
        async with self.lock:
            return list(await (await self.conn.execute(sql, args)).fetchall())

    async def _one(self, sql: str, args: tuple = ()):
        async with self.lock:
            return await (await self.conn.execute(sql, args)).fetchone()

    # ---- users & limits ---------------------------------------------------------------------
    async def upsert_user(self, user_id: int, username: str | None, first_name: str | None):
        await self._exec("INSERT INTO users (user_id, username, first_name, created_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, first_name = excluded.first_name",
                         (user_id, username, first_name, now()))
        return await self.get_user(user_id)

    async def get_user(self, user_id: int):
        return await self._one("SELECT * FROM users WHERE user_id = ?", (user_id,))

    @staticmethod
    def is_premium(user) -> bool:
        return user["premium_until"] > now()

    async def take(self, user_id: int, n: int, limit: int) -> int:
        """Reserve up to n checks from today's allowance in one statement. Returns how many were granted."""
        day = today()
        async with self.lock:
            await self.conn.execute("INSERT OR IGNORE INTO usage (user_id, day, n) VALUES (?, ?, 0)", (user_id, day))
            row = await (await self.conn.execute("SELECT n FROM usage WHERE user_id = ? AND day = ?",
                                                 (user_id, day))).fetchone()
            grant = max(0, min(n, limit - row["n"]))
            if grant:
                await self.conn.execute("UPDATE usage SET n = n + ? WHERE user_id = ? AND day = ?", (grant, user_id, day))
            return grant

    # ---- searches: daily allowance first, then bonus; one transaction ----------------------------
    async def take_search(self, user_id: int, daily: int) -> str | None:
        """'daily' | 'bonus' | None (nothing left)."""
        day = today()
        async with self.lock:
            await self.conn.execute("INSERT OR IGNORE INTO usage (user_id, day) VALUES (?, ?)", (user_id, day))
            cur = await self.conn.execute("UPDATE usage SET s = s + 1 WHERE user_id = ? AND day = ? AND s < ?",
                                          (user_id, day, daily))
            if cur.rowcount:
                return "daily"
            cur = await self.conn.execute("UPDATE users SET bonus = bonus - 1 WHERE user_id = ? AND bonus > 0", (user_id,))
            return "bonus" if cur.rowcount else None

    async def refund_search(self, user_id: int, source: str) -> None:
        if source == "daily":
            await self._exec("UPDATE usage SET s = MAX(0, s - 1) WHERE user_id = ? AND day = ?", (user_id, today()))
        elif source == "bonus":
            await self._exec("UPDATE users SET bonus = bonus + 1 WHERE user_id = ?", (user_id,))

    async def searches_today(self, user_id: int) -> int:
        row = await self._one("SELECT s FROM usage WHERE user_id = ? AND day = ?", (user_id, today()))
        return row["s"] if row else 0

    # ---- referrals ---------------------------------------------------------------------------------
    async def new_user_with_ref(self, user_id: int, username: str | None, first_name: str | None, ref: int | None) -> bool:
        """Creates the user; `ref` sticks only if the user is new and didn't invite themselves. True if new."""
        ref = ref if ref and ref != user_id else None
        if ref and not await self.get_user(ref):
            ref = None
        cur = await self._exec("INSERT OR IGNORE INTO users (user_id, username, first_name, created_at, ref_by) "
                               "VALUES (?, ?, ?, ?, ?)", (user_id, username, first_name, now(), ref))
        return bool(cur.rowcount)

    async def mark_subscribed(self, user_id: int) -> None:
        await self._exec("UPDATE users SET subscribed_at = ? WHERE user_id = ? AND subscribed_at = 0", (now(), user_id))

    async def credit_referral(self, user_id: int, ref_bonus: int, invite_bonus: int, milestone: int,
                              milestone_days: int) -> dict | None:
        """Once per invited user, after they subscribed: bonuses to both, Premium days every `milestone` friends."""
        async with self.lock:
            await self.conn.execute("BEGIN IMMEDIATE")
            try:
                cur = await self.conn.execute("UPDATE users SET ref_counted = 1, bonus = bonus + ? WHERE user_id = ? "
                                              "AND ref_by IS NOT NULL AND ref_counted = 0 AND subscribed_at > 0",
                                              (invite_bonus, user_id))
                if not cur.rowcount:
                    await self.conn.execute("ROLLBACK")
                    return None
                ref = (await (await self.conn.execute("SELECT ref_by FROM users WHERE user_id = ?",
                                                      (user_id,))).fetchone())[0]
                await self.conn.execute("UPDATE users SET refs = refs + 1, bonus = bonus + ? WHERE user_id = ?",
                                        (ref_bonus, ref))
                refs = (await (await self.conn.execute("SELECT refs FROM users WHERE user_id = ?", (ref,))).fetchone())[0]
                premium = refs % milestone == 0
                if premium:
                    await self.conn.execute("UPDATE users SET premium_until = MAX(premium_until, ?) + ? WHERE user_id = ?",
                                            (now(), milestone_days * 86400, ref))
                await self.conn.execute("COMMIT")
                return {"referrer": ref, "refs": refs, "premium": premium}
            except BaseException:
                await self.conn.execute("ROLLBACK")
                raise

    async def give_back(self, user_id: int, n: int) -> None:
        if n > 0:
            await self._exec("UPDATE usage SET n = MAX(0, n - ?) WHERE user_id = ? AND day = ?", (n, user_id, today()))

    async def used_today(self, user_id: int) -> int:
        row = await self._one("SELECT n FROM usage WHERE user_id = ? AND day = ?", (user_id, today()))
        return row["n"] if row else 0

    # ---- check cache --------------------------------------------------------------------------
    async def cached(self, name: str, max_age: int):
        return await self._one("SELECT * FROM checks WHERE name = ? AND checked_at > ?", (name, now() - max_age))

    async def save_check(self, name: str, status: str) -> None:
        await self._exec("INSERT INTO checks (name, status, checked_at) VALUES (?, ?, ?) "
                         "ON CONFLICT(name) DO UPDATE SET status = excluded.status, checked_at = excluded.checked_at",
                         (name, status, now()))

    # ---- watch list ----------------------------------------------------------------------------
    async def watch_add(self, user_id: int, name: str, status: str | None, limit: int) -> bool:
        async with self.lock:
            n = (await (await self.conn.execute("SELECT COUNT(*) FROM watch WHERE user_id = ?", (user_id,))).fetchone())[0]
            exists = await (await self.conn.execute("SELECT 1 FROM watch WHERE user_id = ? AND name = ?",
                                                    (user_id, name))).fetchone()
            if exists:
                return True
            if n >= limit:
                return False
            await self.conn.execute("INSERT INTO watch (user_id, name, last_status, added_at, checked_at) VALUES (?,?,?,?,?)",
                                    (user_id, name, status, now(), now()))
            return True

    async def watch_remove(self, user_id: int, name: str) -> bool:
        cur = await self._exec("DELETE FROM watch WHERE user_id = ? AND name = ?", (user_id, name))
        return bool(cur.rowcount)

    async def watch_list(self, user_id: int):
        return await self._all("SELECT * FROM watch WHERE user_id = ? ORDER BY added_at", (user_id,))

    async def watch_due(self, free_every: int, premium_every: int, limit: int):
        """Watch entries whose next re-check time has come (Premium users are re-checked more often)."""
        t = now()
        return await self._all(
            "SELECT w.*, u.premium_until FROM watch w JOIN users u ON u.user_id = w.user_id "
            "WHERE w.checked_at < CASE WHEN u.premium_until > ? THEN ? ELSE ? END ORDER BY w.checked_at LIMIT ?",
            (t, t - premium_every, t - free_every, limit))

    async def watch_mark(self, user_id: int, name: str, status: str) -> None:
        await self._exec("UPDATE watch SET last_status = ?, checked_at = ? WHERE user_id = ? AND name = ?",
                         (status, now(), user_id, name))

    # ---- orders ---------------------------------------------------------------------------------
    async def create_order(self, user_id: int, plan: dict) -> dict:
        cur = await self._exec("INSERT INTO orders (user_id, plan_id, days, searches, stars, token, created_at) "
                               "VALUES (?,?,?,?,?,?,?)", (user_id, plan["id"], plan.get("days", 0), plan.get("searches", 0),
                                                          plan["stars"], secrets.token_hex(8), now()))
        return dict(await self.get_order(cur.lastrowid))

    async def get_order(self, oid: int):
        return await self._one("SELECT * FROM orders WHERE id = ?", (oid,))

    async def pay_and_apply(self, oid: int, charge_id: str) -> bool:
        async with self.lock:
            await self.conn.execute("BEGIN IMMEDIATE")
            try:
                o = await (await self.conn.execute("SELECT * FROM orders WHERE id = ?", (oid,))).fetchone()
                cur = await self.conn.execute("UPDATE orders SET status = 'paid', charge_id = ?, paid_at = ? "
                                              "WHERE id = ? AND status = 'pending'", (charge_id, now(), oid))
                if not o or not cur.rowcount:
                    await self.conn.execute("ROLLBACK")
                    return False
                if o["days"]:
                    await self.conn.execute("UPDATE users SET premium_until = MAX(premium_until, ?) + ? WHERE user_id = ?",
                                            (now(), o["days"] * 86400, o["user_id"]))
                if o["searches"]:
                    await self.conn.execute("UPDATE users SET bonus = bonus + ? WHERE user_id = ?",
                                            (o["searches"], o["user_id"]))
                await self.conn.execute("COMMIT")
                return True
            except BaseException:
                await self.conn.execute("ROLLBACK")
                raise

    async def stats(self) -> dict:
        row = await self._one(
            "SELECT (SELECT COUNT(*) FROM users) AS users, (SELECT COUNT(*) FROM users WHERE premium_until > ?) AS premium,"
            " (SELECT COUNT(*) FROM users WHERE ref_counted = 1) AS refs,"
            " (SELECT COALESCE(SUM(n), 0) FROM usage WHERE day = ?) AS today, (SELECT COUNT(*) FROM watch) AS watching,"
            " (SELECT COALESCE(SUM(stars), 0) FROM orders WHERE status = 'paid' AND paid_at > ?) AS stars30",
            (now(), today(), now() - 30 * 86400))
        return dict(row)
