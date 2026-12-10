from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

DEFAULT_PLANS = [
    {"id": "w1", "title": "Неделя", "days": 7, "stars": 59},
    {"id": "m1", "title": "Месяц", "days": 30, "stars": 179, "badge": "Хит"},
    {"id": "y1", "title": "Год", "days": 365, "stars": 1290, "badge": "−40%"},
]
# one-off packs of extra searches (spent after the daily free ones, never expire)
DEFAULT_PACKS = [
    {"id": "s10", "title": "10 поисков", "searches": 10, "stars": 29},
    {"id": "s30", "title": "30 поисков", "searches": 30, "stars": 69, "badge": "−20%"},
    {"id": "s100", "title": "100 поисков", "searches": 100, "stars": 179, "badge": "−38%"},
]


@dataclass(frozen=True)
class Config:
    bot_token: str
    db_path: str
    admin_ids: frozenset[int]
    brand: str
    support_username: str | None
    # the dedicated checker account (Telethon); empty session = demo mode
    checker_session: str = ""
    checker_api_id: int = 0
    checker_api_hash: str = ""
    check_delay: float = 3.0          # seconds between checks (one queue for everybody)
    checker_daily_cap: int = 800      # protects the checker account
    cache_minutes: int = 30
    free_searches: int = 3            # searches per day (6 symbols / by word)
    premium_searches: int = 50        # all modes incl. 5 symbols and masks
    free_daily: int = 10              # single name checks per day (text / list)
    premium_daily: int = 300
    free_batch: int = 15              # names checked per search / list
    premium_batch: int = 30
    # referrals: counted only for NEW users who subscribed to the required channel
    required_channel: str = ""        # @channel or -100…; the bot must be an admin there to see members
    ref_bonus: int = 1                # searches for the inviter per confirmed friend
    invite_bonus: int = 1             # searches for the friend
    ref_milestone: int = 20           # every N friends → Premium days
    ref_milestone_days: int = 7
    webapp_url: str = ""
    webapp_host: str = "127.0.0.1"
    webapp_port: int = 8091
    packs: list[dict] = field(default_factory=list)
    free_watch: int = 3
    premium_watch: int = 50
    plans: list[dict] = field(default_factory=list)
    demo_payments: bool = False

    def plan(self, pid: str) -> dict | None:
        return next((p for p in self.plans if p["id"] == pid), None)

    def pack(self, pid: str) -> dict | None:
        return next((p for p in self.packs if p["id"] == pid), None)


def load_config() -> Config:
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN не задан (см. .env.example)")
    return Config(
        bot_token=token,
        db_path=os.getenv("DB_PATH", "nick.db"),
        admin_ids=frozenset(int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x),
        brand=os.getenv("BRAND", "Bubble Nick"),
        support_username=(os.getenv("SUPPORT_USERNAME") or "").lstrip("@") or None,
        checker_session=os.getenv("CHECKER_SESSION", "").strip(),
        checker_api_id=int(os.getenv("CHECKER_API_ID", "0") or 0),
        checker_api_hash=os.getenv("CHECKER_API_HASH", "").strip(),
        check_delay=float(os.getenv("CHECK_DELAY", "3")),
        checker_daily_cap=int(os.getenv("CHECKER_DAILY_CAP", "800")),
        cache_minutes=int(os.getenv("CACHE_MINUTES", "30")),
        free_searches=int(os.getenv("FREE_SEARCHES", "3")),
        premium_searches=int(os.getenv("PREMIUM_SEARCHES", "50")),
        free_daily=int(os.getenv("FREE_DAILY", "10")),
        premium_daily=int(os.getenv("PREMIUM_DAILY", "300")),
        required_channel=os.getenv("REQUIRED_CHANNEL", "").strip(),
        ref_bonus=int(os.getenv("REF_BONUS", "1")),
        invite_bonus=int(os.getenv("INVITE_BONUS", "1")),
        ref_milestone=int(os.getenv("REF_MILESTONE", "20")),
        ref_milestone_days=int(os.getenv("REF_MILESTONE_DAYS", "7")),
        webapp_url=os.getenv("WEBAPP_URL", "").rstrip("/"),
        webapp_port=int(os.getenv("WEBAPP_PORT", "8091")),
        plans=DEFAULT_PLANS,
        packs=DEFAULT_PACKS,
        demo_payments=os.getenv("DEMO_PAYMENTS", "0") == "1",
    )
