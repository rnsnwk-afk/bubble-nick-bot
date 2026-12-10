"""Mandatory channel subscription. A referral counts only after the invited (new) user really subscribed:
checked with getChatMember (the bot must be an admin of the channel to see its members)."""
from __future__ import annotations

import logging
import time

from bot import texts
from bot.config import Config
from bot.db import Database
from bot.services.tg import tg_call

log = logging.getLogger(__name__)
MEMBER = ("member", "administrator", "creator", "restricted")
CACHE_SEC = 600


class Gate:
    def __init__(self, bot, db: Database, cfg: Config) -> None:
        self.bot, self.db, self.cfg = bot, db, cfg
        self._ok: dict[int, float] = {}
        self._credited: set[int] = set()      # users whose subscription was already recorded in this process
        self._link: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.required_channel)

    async def link(self) -> str:
        if self._link is None:
            ch = self.cfg.required_channel
            if ch.startswith("@"):
                self._link = f"https://t.me/{ch[1:]}"
            else:
                chat = await tg_call(lambda: self.bot.get_chat(ch), "get channel")
                self._link = (chat and (chat.invite_link or (chat.username and f"https://t.me/{chat.username}"))) or ""
        return self._link

    async def is_subscribed(self, uid: int, fresh: bool = False) -> bool:
        if not self.enabled:
            return True
        if not fresh and time.time() - self._ok.get(uid, 0) < CACHE_SEC:
            return True
        m = await tg_call(lambda: self.bot.get_chat_member(self.cfg.required_channel, uid), "channel member")
        ok = bool(m) and m.status in MEMBER
        if ok:
            self._ok[uid] = time.time()
        else:
            self._ok.pop(uid, None)
        return ok

    async def check(self, uid: int) -> bool:
        """Gate for every action: subscribed? The first positive check also records it and credits a referral,
        so a friend who subscribed but never pressed «Я подписался» still counts."""
        ok = await self.is_subscribed(uid)
        if ok and self.enabled and uid not in self._credited:
            await self._record(uid)
        return ok

    async def confirm(self, uid: int) -> bool:
        """Called when the user is (or says they are) subscribed: marks it and credits a pending referral."""
        if not await self.is_subscribed(uid, fresh=True):
            return False
        await self._record(uid)
        return True

    async def _record(self, uid: int) -> None:
        self._credited.add(uid)
        await self.db.mark_subscribed(uid)
        c = self.cfg
        res = await self.db.credit_referral(uid, c.ref_bonus, c.invite_bonus, c.ref_milestone, c.ref_milestone_days)
        if res:
            log.info("referral confirmed: %s invited %s (%d total)", res["referrer"], uid, res["refs"])
            await tg_call(lambda: self.bot.send_message(res["referrer"], texts.ref_credited(c, res)), "ref notice")
            await tg_call(lambda: self.bot.send_message(uid, texts.invite_credited(c)), "invite notice")
