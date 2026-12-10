"""Careful live e2e: a test account talks to the bot, the dedicated checker account does ~6 real checks (4 s apart).

    API_ID=... API_HASH=... ADMIN_SESSION=... BOT_USERNAME=... python -m tests.e2e_telethon
"""
from __future__ import annotations

import asyncio
import os
import random
import string

from telethon import TelegramClient
from telethon.tl import types

BOT = os.environ["BOT_USERNAME"]
results: list[bool] = []


def check(name, cond, extra=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name, extra)


async def final_reply(c, bot, after, done, timeout=60):
    """Waits until a bot message after `after` satisfies `done` (the bot edits its message in place)."""
    for _ in range(int(timeout * 2)):
        for m in await c.get_messages(bot, limit=5):
            if m.id > after and not m.out and done(m.raw_text or ""):
                return m
        await asyncio.sleep(0.5)
    return None


async def main():
    c = TelegramClient(os.environ["ADMIN_SESSION"], int(os.environ["API_ID"]), os.environ["API_HASH"])
    await c.start()
    bot = await c.get_entity(BOT)

    s = await c.send_message(bot, "/start")
    m = await final_reply(c, bot, s.id, lambda t: "юзернейм" in t, 20)
    ce = sum(isinstance(x, types.MessageEntityCustomEmoji) for x in (m.entities or [])) if m else 0
    check("/start: баннер и приветствие", m and m.photo, f"премиум-эмодзи: {ce}")
    await asyncio.sleep(3)

    s = await c.send_message(bot, "@durov")
    m = await final_reply(c, bot, s.id, lambda t: "durov" in t and "Проверяю" not in t)
    check("@durov → занят (+ кем)", m and "занят" in m.raw_text, m.raw_text.replace("\n", " ")[:90] if m else "")
    await asyncio.sleep(3)

    rnd = "bn" + "".join(random.choice(string.ascii_lowercase) for _ in range(9)) + "x"
    s = await c.send_message(bot, rnd)
    m = await final_reply(c, bot, s.id, lambda t: rnd in t and "Проверяю" not in t)
    check(f"@{rnd} → свободен", m and "свободен" in m.raw_text)
    await asyncio.sleep(3)

    s = await c.send_message(bot, "abc")
    m = await final_reply(c, bot, s.id, lambda t: "abc" in t)
    check("abc → отсечено правилами без проверки", m and "не подходит" in m.raw_text)
    await asyncio.sleep(3)

    names = ["telegram", "bubble" + rnd[2:8], "durov", "bad__name", "botfather"]
    s = await c.send_message(bot, ", ".join(names))
    m = await final_reply(c, bot, s.id, lambda t: "Свободно:" in t, 90)
    text = m.raw_text if m else ""
    check("список: свободные, занятые и пропущенные", "Заняты" in text and "Пропущены" in text,
          text.replace("\n", " ")[:120])
    await asyncio.sleep(3)

    durov_msg = await final_reply(c, bot, 0, lambda t: t.startswith("❌") or "@durov занят" in t, 5)
    btn = None
    for mm in await c.get_messages(bot, limit=15):
        for row in (mm.buttons or []):
            for b in row:
                if getattr(b, "data", b"") and b.data.startswith(b"watch:"):
                    btn = (mm, b.data)
                    break
            if btn:
                break
        if btn:
            break
    if btn:
        last = (await c.get_messages(bot, limit=1))[0].id
        await btn[0].click(data=btn[1])
        w = await final_reply(c, bot, last, lambda t: "Слежу" in t, 20)
        check("кнопка «Следить» добавила имя в слежку", w, w.raw_text[:60] if w else "")
    else:
        check("кнопка «Следить» есть под занятым именем", False)
    await c.disconnect()
    print(f"\n{sum(results)}/{len(results)} passed")


asyncio.run(main())
