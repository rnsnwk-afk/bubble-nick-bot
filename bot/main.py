from __future__ import annotations

import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, MenuButtonWebApp, WebAppInfo
from aiohttp import web

from bot import texts
from bot.config import load_config
from bot.db import Database
from bot.handlers import user
from bot.services.checker import Checker, CheckerBusy, build_backend
from bot.services.gate import Gate
from bot.services.search import Searcher
from bot.webapp import build_app
from bot.services import tme
from bot.services.tg import tg_call
from bot.ui import PremiumFallbackMiddleware

WATCH_FREE_EVERY = 12 * 3600       # how often a watched name is re-checked
WATCH_PREMIUM_EVERY = 3600


async def watch_job(bot: Bot, db: Database, checker: Checker) -> None:
    """Re-checks watched names in the background (lowest queue priority) and reports when one frees up."""
    while True:
        try:
            for row in await db.watch_due(WATCH_FREE_EVERY, WATCH_PREMIUM_EVERY, 20):
                try:
                    status, _ = await checker.check(row["name"], priority=2, max_age=600)
                except CheckerBusy:
                    break
                await db.watch_mark(row["user_id"], row["name"], status)
                if status == "free" and row["last_status"] != "free":
                    await tg_call(lambda r=row: bot.send_message(r["user_id"], texts.freed(r["name"])), "freed notice")
        except Exception:
            logging.exception("watch job failed")
        await asyncio.sleep(300)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    db = Database(cfg.db_path)
    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(PremiumFallbackMiddleware())
    checker: Checker | None = None
    job: asyncio.Task | None = None
    runner: web.AppRunner | None = None
    try:
        await db.connect()
        backends = build_backend(cfg)
        checker = Checker(db, backends, cfg.check_delay, cfg.checker_daily_cap, cfg.cache_minutes * 60,
                          prefilter=tme.prefilter if backends[0].name == "telegram" else None)
        await checker.start()
        searcher = Searcher(db, cfg, checker)
        gate = Gate(bot, db, cfg)
        runner = web.AppRunner(build_app(db, searcher, gate, bot, cfg.bot_token, 86400))
        await runner.setup()
        await web.TCPSite(runner, cfg.webapp_host, cfg.webapp_port).start()
        dp = Dispatcher()
        dp["db"], dp["cfg"], dp["checker"], dp["searcher"], dp["gate"] = db, cfg, checker, searcher, gate
        dp.include_router(user.router)
        await tg_call(lambda: bot.set_my_short_description(
            "Подбираю красивые свободные юзернеймы: 6 символов бесплатно, 5 символов и маски в Premium."), "short desc")
        await tg_call(lambda: bot.set_my_description(
            "✨ Bubble Nick находит свободные красивые юзернеймы для Telegram.\n\n"
            "• 3 бесплатных поиска в день: ники из 6 символов и по твоему слову\n"
            "• Premium: ники из 5 символов, поиск по маске, слежка за именами\n"
            "• Приглашай друзей и получай бонусные поиски\n\n"
            + (f"Канал: {cfg.required_channel}" if cfg.required_channel else "")), "description")
        await bot.set_my_commands([BotCommand(command="find", description="Найти красивый юзернейм"),
                                   BotCommand(command="watch", description="Слежка за именами"),
                                   BotCommand(command="ref", description="Пригласить друзей"),
                                   BotCommand(command="premium", description="Premium"),
                                   BotCommand(command="help", description="Как пользоваться")])
        if cfg.webapp_url:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Найти ник",
                                                                        web_app=WebAppInfo(url=f"{cfg.webapp_url}/app/")))
        if not cfg.required_channel:
            logging.warning("REQUIRED_CHANNEL is empty: subscription gate is OFF and referrals count without it")
        if cfg.demo_payments:
            logging.warning("DEMO_PAYMENTS=1: demo Premium button is ON. Never use this in production!")
        job = asyncio.create_task(watch_job(bot, db, checker))
        me = await bot.get_me()
        logging.info("Bot @%s started (checker: %s ×%d, %.1fs between checks, cap %d/day)", me.username, checker.name,
                     len(backends), cfg.check_delay, cfg.checker_daily_cap)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        if job:
            job.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await job
        if runner:
            await runner.cleanup()
        if checker:
            await checker.stop()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
