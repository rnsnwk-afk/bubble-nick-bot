"""Mini App screenshots on a temp DB with the demo checker (no Telegram).    python -m tests.preview OUT"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from dataclasses import replace

os.environ.setdefault("BOT_TOKEN", "1:PREVIEW")
from aiohttp import web  # noqa: E402

from bot.config import load_config  # noqa: E402
from bot.db import Database  # noqa: E402
from bot.services.checker import Checker, DemoBackend  # noqa: E402
from bot.services.gate import Gate  # noqa: E402
from bot.services.search import Searcher  # noqa: E402
from bot.webapp import build_app  # noqa: E402
from tests.test_nick import FakeTgBot, _sign  # noqa: E402

PORT, UID = 8096, 777
STUB = """window.Telegram={WebApp:{initData:%s,platform:'ios',ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},
disableVerticalSwipes(){},openLink(){},openTelegramLink(u){window.__opened=u},openInvoice(u,cb){cb('cancelled')},
HapticFeedback:{impactOccurred(){},notificationOccurred(){}}}};"""


async def main(out: str) -> None:
    from playwright.async_api import async_playwright
    cfg = replace(load_config(), required_channel="@bubble_channel", demo_payments=True)
    db = Database(os.path.join(tempfile.mkdtemp(), "p.db"))
    await db.connect()
    await db.upsert_user(UID, "zari", "Зари")
    await db._exec("UPDATE users SET refs = 3, bonus = 7 WHERE user_id = ?", (UID,))
    for n in ("bikozu", "lorena"):
        await db.watch_add(UID, n, "taken", 3)
    checker = Checker(db, DemoBackend(), 0.05, 10_000, 1800)
    await checker.start()
    bot = FakeTgBot(members={UID})
    app = build_app(db, Searcher(db, cfg, checker), Gate(bot, db, cfg), bot, cfg.bot_token, 86400)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", PORT).start()
    os.makedirs(out, exist_ok=True)
    body = STUB % json.dumps(_sign(cfg.bot_token, {"id": UID, "first_name": "Зари"}))
    errors: list[str] = []
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.route("https://telegram.org/js/telegram-web-app.js",
                       (lambda bb: (lambda r: r.fulfill(body=bb, content_type="text/javascript")))(body))
        await pg.goto(f"http://127.0.0.1:{PORT}/app/")
        await pg.wait_for_selector(".mode")
        await pg.wait_for_timeout(700)
        await pg.screenshot(path=f"{out}/1_find.png")
        await pg.click("#go")
        await pg.wait_for_timeout(500)
        await pg.screenshot(path=f"{out}/2_progress.png")
        await pg.wait_for_selector(".name-row, .empty", timeout=20000)
        await pg.wait_for_timeout(500)
        await pg.screenshot(path=f"{out}/3_results.png", full_page=True)
        for t, n in (("watch", 4), ("friends", 5), ("profile", 6)):
            await pg.click(f"[data-tab={t}]")
            await pg.wait_for_timeout(900)
            await pg.screenshot(path=f"{out}/{n}_{t}.png")
        await b.close()
    await runner.cleanup()
    await checker.stop()
    await db.close()
    print("JS errors:", errors or "none")


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "preview"))
