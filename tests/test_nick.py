"""Offline tests for the username finder. Nothing here talks to Telegram.

    python -m unittest -v tests.test_nick
"""
from __future__ import annotations

import asyncio
import os
import tempfile
import time
import unittest

os.environ.setdefault("BOT_TOKEN", "123456:TEST")

from bot import texts  # noqa: E402
from bot.db import Database  # noqa: E402
from bot.services import tme  # noqa: E402
from bot.services.checker import Checker, CheckerBusy, DemoBackend, Flood  # noqa: E402
from bot.services.names import beautiful, from_mask, generate, is_valid, mask_problem, parse_list, problem  # noqa: E402


class NamesTest(unittest.TestCase):
    def test_rules(self):
        for ok in ("durov", "coffee_hub", "a1234", "x" * 32):
            self.assertTrue(is_valid(ok), ok)
        for bad, why in (("abcd", "5 до 32"), ("1coffee", "с буквы"), ("coffee_", "на _"), ("cof__fee", "двойного"),
                         ("кофе12", "латиница"), ("x" * 33, "5 до 32")):
            self.assertFalse(is_valid(bad), bad)
            self.assertIn(why, problem(bad))

    def test_parse_list(self):
        self.assertEqual(parse_list("@Durov, t.me/Telegram\nhttps://t.me/botfather  durov ; x", 10),
                         ["durov", "telegram", "botfather", "x"])
        self.assertEqual(len(parse_list(" ".join(f"name{i}x" for i in range(50)), 20)), 20)

    def test_generate(self):
        w = generate("word", 15, word="Coffee!", seed=1)
        self.assertEqual(w[0], "coffee")
        self.assertTrue(all(is_valid(n) and "coffee" in n for n in w))
        self.assertEqual(len(set(w)), len(w))
        p = generate("pretty", 10, 6, seed=2)
        self.assertTrue(all(len(n) == 6 and is_valid(n) for n in p))
        r = generate("random", 10, 7, seed=3)
        self.assertTrue(all(len(n) == 7 and n[0].isalpha() for n in r))
        self.assertEqual(generate("word", 5, word="!!!"), [])


class FindTest(unittest.TestCase):
    def test_beautiful_lengths_and_readability(self):
        for n in (5, 6):
            names = beautiful(n, 30, seed=n)
            self.assertGreaterEqual(len(names), 25)
            self.assertTrue(all(len(x) == n and is_valid(x) for x in names))
            for x in names:                                              # no 3 consonants in a row: readable
                self.assertNotRegex(x, r"[bcdfghjklmnpqrstvwxz]{3}")

    def test_masks(self):
        self.assertTrue(all(x.startswith("max") and len(x) == 5 for x in from_mask("max**", 10, seed=1)))
        cv = from_mask("CVCVC", 10, seed=2)
        self.assertTrue(all(x[1] in "aeiou" and x[0] not in "aeiou" for x in cv))
        self.assertTrue(all(x[-2:].isdigit() for x in from_mask("neo##", 5, seed=3)))
        for bad in ("max", "1ab**", "maxim", "ab*_", "ab cd*"):
            self.assertIsNotNone(mask_problem(bad), bad)
        self.assertIsNone(mask_problem("CVCVC"))


class TmeTest(unittest.TestCase):
    def test_parse(self):
        page = ('<meta property="og:title" content="Durov&#39;s Channel">'
                '<div class="tgme_page_extra">\n 1 234 567 subscribers\n</div>')
        self.assertEqual(tme.parse(page), {"title": "Durov's Channel", "kind": "channel", "extra": "1 234 567 subscribers"})
        self.assertIsNone(tme.parse('<meta property="og:title" content="Telegram: Contact @nobody">'))
        self.assertEqual(tme.parse('<meta property="og:title" content="Pavel">')["kind"], "user")


class FakeBackend:
    name = "fake"

    def __init__(self, answers=None, flood_once: int = 0):
        self.calls: list[str] = []
        self.answers = answers or {}
        self.flood_once = flood_once

    async def start(self):
        pass

    async def stop(self):
        pass

    async def check(self, name):
        self.calls.append(name)
        if self.flood_once:
            s, self.flood_once = self.flood_once, 0
            raise Flood(s)
        await asyncio.sleep(0.01)
        return self.answers.get(name, "free")


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Database(os.path.join(tempfile.mkdtemp(), "n.db"))
        await self.db.connect()

    async def asyncTearDown(self):
        await self.db.close()


class CheckerTest(Base):
    async def make(self, backend, delay=0.01, cap=1000):
        c = Checker(self.db, backend, delay, cap, cache_sec=1800)
        await c.start()
        self.addAsyncCleanup(c.stop)
        return c

    async def test_dedup_and_cache(self):
        b = FakeBackend({"taken1": "taken"})
        c = await self.make(b)
        res = await asyncio.gather(*(c.check("taken1") for _ in range(5)))
        self.assertEqual(b.calls, ["taken1"])                          # five callers, one request
        self.assertTrue(all(r[0] == "taken" for r in res))
        self.assertEqual(await c.check("taken1"), ("taken", True))       # cached now
        self.assertEqual(await c.check("bad__name"), ("invalid", True))  # never sent
        self.assertEqual(b.calls, ["taken1"])

    async def test_flood_pauses_queue_and_retries(self):
        b = FakeBackend(flood_once=1)
        c = await self.make(b)
        t0 = time.time()
        self.assertEqual((await c.check("someone"))[0], "free")
        self.assertGreaterEqual(time.time() - t0, 1.5)                   # waited out the flood (+1s safety)
        self.assertEqual(b.calls, ["someone", "someone"])

    async def test_pool_switches_account_on_flood(self):
        a, b = FakeBackend(flood_once=600), FakeBackend()
        c = Checker(self.db, [a, b], 0.01, 1000, 1800)
        await c.start()
        self.addAsyncCleanup(c.stop)
        t0 = time.time()
        self.assertEqual((await c.check("poolname"))[0], "free")
        self.assertLess(time.time() - t0, 2)                              # didn't wait out the 600 s flood
        self.assertEqual((a.calls, b.calls), (["poolname"], ["poolname"]))

    async def test_prefilter_saves_account_checks(self):
        b = FakeBackend()

        async def pre(name):
            return "taken" if name == "publicchan" else None
        c = Checker(self.db, b, 0.01, 1000, 1800, prefilter=pre)
        await c.start()
        self.addAsyncCleanup(c.stop)
        self.assertEqual((await c.check("publicchan"))[0], "taken")
        self.assertEqual((await c.check("hiddenname"))[0], "free")
        self.assertEqual(b.calls, ["hiddenname"])                         # public one never reached the account
        self.assertEqual(c.prefiltered, 1)

    async def test_long_flood_fails_fast(self):
        b = FakeBackend(flood_once=10_000)
        c = await self.make(b)
        with self.assertRaises(CheckerBusy) as cm:
            await c.check("victim")
        self.assertGreater(cm.exception.retry_in, 9000)                  # the user is told when to come back
        with self.assertRaises(CheckerBusy):
            await c.check("another")                                     # paused: rejected right away

    async def test_daily_cap(self):
        c = await self.make(FakeBackend(), cap=2)
        await c.check("first1")
        await c.check("second")
        with self.assertRaises(CheckerBusy):
            await c.check("third3")

    async def test_priority_interactive_first(self):
        b = FakeBackend()
        c = await self.make(b, delay=0.05)
        bg = [asyncio.create_task(c.check(f"bgname{i}", priority=2)) for i in range(4)]
        await asyncio.sleep(0.01)
        await c.check("urgent", priority=0)
        self.assertLess(b.calls.index("urgent"), 3)                      # jumped ahead of background work
        await asyncio.gather(*bg)

    async def test_demo_backend_is_stable(self):
        d = DemoBackend()
        self.assertEqual(await d.check("telegram_official"), "taken")
        self.assertEqual(await d.check("coffeehub"), await d.check("coffeehub"))


class DbTest(Base):
    async def test_take_is_atomic_and_partial(self):
        await self.db.upsert_user(1, "u", "U")
        got = await asyncio.gather(*(self.db.take(1, 7, 20) for _ in range(5)))
        self.assertEqual(sum(got), 20)                                   # never past the limit
        await self.db.give_back(1, 5)
        self.assertEqual(await self.db.take(1, 9, 20), 5)                # partial grant

    async def test_watch(self):
        await self.db.upsert_user(1, "u", "U")
        self.assertTrue(await self.db.watch_add(1, "aaaaa", "taken", 2))
        self.assertTrue(await self.db.watch_add(1, "aaaaa", "taken", 2))   # duplicate is fine
        self.assertTrue(await self.db.watch_add(1, "bbbbb", "taken", 2))
        self.assertFalse(await self.db.watch_add(1, "ccccc", "taken", 2))  # limit
        await self.db._exec("UPDATE watch SET checked_at = 0")
        self.assertEqual(len(await self.db.watch_due(3600, 600, 10)), 2)
        await self.db.watch_mark(1, "aaaaa", "free")
        self.assertEqual(len(await self.db.watch_due(3600, 600, 10)), 1)
        self.assertTrue(await self.db.watch_remove(1, "bbbbb"))

    async def test_premium_once(self):
        await self.db.upsert_user(1, "u", "U")
        o = await self.db.create_order(1, {"id": "w1", "days": 7, "stars": 39})
        self.assertTrue(await self.db.pay_and_apply(o["id"], "c"))
        self.assertFalse(await self.db.pay_and_apply(o["id"], "c"))
        self.assertTrue(self.db.is_premium(await self.db.get_user(1)))


if __name__ == "__main__":
    unittest.main()


# ---- searches, referrals, Mini App API ---------------------------------------------------------------
import hashlib as _hashlib  # noqa: E402
import hmac as _hmac  # noqa: E402
import json as _json  # noqa: E402
from dataclasses import replace as _replace  # noqa: E402
from types import SimpleNamespace as _NS  # noqa: E402
from urllib.parse import urlencode as _urlencode  # noqa: E402

from aiohttp.test_utils import TestClient as _TC, TestServer as _TS  # noqa: E402

from bot.config import load_config  # noqa: E402
from bot.services.gate import Gate  # noqa: E402
from bot.services.search import Searcher, SearchError  # noqa: E402
from bot.webapp import build_app  # noqa: E402


def _sign(token, user):
    data = {"auth_date": str(int(time.time())), "user": _json.dumps(user, separators=(",", ":"))}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = _hmac.new(b"WebAppData", token.encode(), _hashlib.sha256).digest()
    data["hash"] = _hmac.new(secret, chk.encode(), _hashlib.sha256).hexdigest()
    return _urlencode(data)


class FakeTgBot:
    def __init__(self, members=()):
        self.members, self.sent = set(members), []

    async def get_chat_member(self, chat, uid):
        return _NS(status="member" if uid in self.members else "left")

    async def send_message(self, uid, text, **kw):
        self.sent.append((uid, text))

    async def me(self):
        return _NS(username="nick_bot")

    async def create_invoice_link(self, **kw):
        return "https://t.me/$inv"


class SearchRefTest(Base):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.cfg = _replace(load_config(), required_channel="@chan", free_searches=3, ref_milestone=2)
        self.checker = Checker(self.db, FakeBackend(), 0.0, 10_000, 1800)
        await self.checker.start()
        self.addAsyncCleanup(self.checker.stop)
        self.searcher = Searcher(self.db, self.cfg, self.checker)
        for u in (1, 2, 3, 4):
            await self.db.upsert_user(u, f"u{u}", "U")

    async def test_three_searches_then_bonus(self):
        for _ in range(3):
            self.assertEqual((await self.searcher.run(1, "6"))["source"], "daily")
        with self.assertRaises(SearchError) as cm:
            await self.searcher.run(1, "6")
        self.assertEqual(cm.exception.code, "limit")
        await self.db._exec("UPDATE users SET bonus = 1 WHERE user_id = 1")
        self.assertEqual((await self.searcher.run(1, "6"))["source"], "bonus")
        self.assertEqual((await self.db.get_user(1))["bonus"], 0)

    async def test_premium_kinds_and_no_charge_when_nothing_checked(self):
        with self.assertRaises(SearchError) as cm:
            await self.searcher.run(1, "5")
        self.assertEqual(cm.exception.code, "premium")
        self.searcher.checker = Checker(self.db, FakeBackend(flood_once=99_999), 0.0, 10_000, 1800)
        await self.searcher.checker.start()
        self.addAsyncCleanup(self.searcher.checker.stop)
        with self.assertRaises(SearchError) as cm:
            await self.searcher.run(1, "6")
        self.assertEqual(cm.exception.code, "busy")
        self.assertEqual(await self.db.searches_today(1), 0)                # refunded

    async def test_referral_only_after_subscription_and_only_new_users(self):
        self.assertTrue(await self.db.new_user_with_ref(10, "f", "F", 1))   # new user via link
        self.assertFalse(await self.db.new_user_with_ref(2, "u2", "U", 1))  # existing user: ref ignored
        self.assertTrue(await self.db.new_user_with_ref(11, "s", "S", 11))  # self-invite ignored
        self.assertIsNone((await self.db.get_user(11))["ref_by"])
        bot = FakeTgBot()
        gate = Gate(bot, self.db, self.cfg)
        self.assertFalse(await gate.confirm(10))                            # not subscribed → nothing credited
        self.assertEqual((await self.db.get_user(1))["refs"], 0)
        bot.members.add(10)
        self.assertTrue(await gate.confirm(10))
        self.assertTrue(await gate.confirm(10))                             # second time: no double credit
        u1, u10 = await self.db.get_user(1), await self.db.get_user(10)
        self.assertEqual((u1["refs"], u1["bonus"], u10["bonus"]), (1, self.cfg.ref_bonus, self.cfg.invite_bonus))
        self.assertTrue(any(uid == 1 and f"+{self.cfg.ref_bonus} " in t for uid, t in bot.sent))
        await self.db.new_user_with_ref(12, "g", "G", 1)                    # 2nd friend → milestone (2) → Premium
        bot.members.add(12)
        await gate.confirm(12)
        self.assertTrue(self.db.is_premium(await self.db.get_user(1)))

    async def test_packs_add_bonus(self):
        o = await self.db.create_order(1, self.cfg.pack("s10"))
        self.assertTrue(await self.db.pay_and_apply(o["id"], "c"))
        self.assertEqual((await self.db.get_user(1))["bonus"], 10)
        self.assertFalse(self.db.is_premium(await self.db.get_user(1)))


class MiniAppTest(SearchRefTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.bot = FakeTgBot(members={1})
        self.gate = Gate(self.bot, self.db, self.cfg)
        self.client = _TC(_TS(build_app(self.db, self.searcher, self.gate, self.bot, "1:T", 3600)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    def h(self, uid):
        return {"X-Init-Data": _sign("1:T", {"id": uid, "first_name": "T"})}

    async def test_gate_job_and_isolation(self):
        self.assertEqual((await self.client.get("/api/me")).status, 401)
        r = await self.client.post("/api/search", json={"kind": "6"}, headers=self.h(2))
        self.assertEqual((r.status, (await r.json())["code"]), (403, "subscribe"))   # not subscribed
        me = await (await self.client.get("/api/me", headers=self.h(1))).json()
        self.assertTrue(me["subscribed"])
        self.assertEqual(me["quota"]["left_today"], 3)
        job = (await (await self.client.post("/api/search", json={"kind": "6"}, headers=self.h(1))).json())["job"]
        self.assertEqual((await self.client.get(f"/api/search/{job}", headers=self.h(2))).status, 404)
        for _ in range(50):
            s = await (await self.client.get(f"/api/search/{job}", headers=self.h(1))).json()
            if s["status"] != "running":
                break
            await asyncio.sleep(0.05)
        self.assertEqual(s["status"], "done")
        self.assertEqual(s["quota"]["left_today"], 2)
        r = await self.client.post("/api/search", json={"kind": "mask", "arg": "max**"}, headers=self.h(1))
        self.assertEqual((await r.json())["code"], "premium")
        r = await self.client.post("/api/order", json={"item": "s30"}, headers=self.h(1))
        self.assertEqual((await r.json())["url"], "https://t.me/$inv")


class GateSilentSubscribeTest(SearchRefTest):
    async def test_referral_counts_without_pressing_button(self):
        await self.db.new_user_with_ref(20, "f", "F", 1)
        bot = FakeTgBot(members={20})
        gate = Gate(bot, self.db, self.cfg)
        self.assertTrue(await gate.check(20))           # just used the bot, never pressed «Я подписался»
        self.assertTrue(await gate.check(20))
        self.assertEqual((await self.db.get_user(1))["refs"], 1)


class FragmentResultTest(SearchRefTest):
    async def test_five_letter_search_reports_fragment_lots(self):
        class AllFragment(FakeBackend):
            async def check(self, name):
                self.calls.append(name)
                return "fragment"
        self.searcher.checker = Checker(self.db, AllFragment(), 0.0, 10_000, 1800)
        await self.searcher.checker.start()
        self.addAsyncCleanup(self.searcher.checker.stop)
        await self.db._exec("UPDATE users SET premium_until = ? WHERE user_id = 1", (int(time.time()) + 86400,))
        res = await self.searcher.run(1, "5")
        self.assertEqual(res["free"], [])
        self.assertTrue(0 < len(res["fragment"]) <= 10)
        self.assertTrue(all(len(n) == 5 for n in res["fragment"]))
        text = texts.found(res["free"], res["label"], res["fragment"])
        self.assertIn("fragment.com/username/", text)
        self.assertNotIn("всё занято", text)
