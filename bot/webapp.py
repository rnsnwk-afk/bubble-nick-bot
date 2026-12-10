"""Mini App API for Bubble Nick. Every /api call carries Telegram's signed initData; the user id comes only
from it. Searches run as background jobs the app polls for progress."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web

from bot.db import Database
from bot.services.gate import Gate
from bot.services.names import normalize, problem
from bot.services.search import PREMIUM_KINDS, Searcher, SearchError

STATIC = Path(__file__).resolve().parent.parent / "webapp"
UID = web.RequestKey("uid", int)
WRITES_PER_MIN = 40
JOB_TTL = 900


def check_init_data(init_data: str, bot_token: str, max_age: int) -> dict | None:
    """Returns the Telegram user dict if initData is authentic and fresh."""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        return None
    try:
        if time.time() - int(pairs.get("auth_date", "0")) > max_age:
            return None
        user = json.loads(pairs.get("user", "{}"))
    except ValueError:
        return None
    return user if isinstance(user, dict) and isinstance(user.get("id"), int) else None


def build_app(db: Database, searcher: Searcher, gate: Gate, bot, bot_token: str, max_age: int) -> web.Application:
    writes: dict[int, deque] = defaultdict(deque)
    jobs: dict[str, dict] = {}
    cfg = searcher.cfg

    @web.middleware
    async def auth(request: web.Request, handler):
        if not request.path.startswith("/api/"):
            return await handler(request)
        user = check_init_data(request.headers.get("X-Init-Data", ""), bot_token, max_age)
        if not user:
            return web.json_response({"error": "unauthorized"}, status=401)
        request[UID] = user["id"]
        await db.new_user_with_ref(user["id"], user.get("username"), user.get("first_name"), None)
        await db.upsert_user(user["id"], user.get("username"), user.get("first_name"))
        if request.method == "POST":
            q = writes[user["id"]]
            t = time.monotonic()
            while q and t - q[0] > 60:
                q.popleft()
            if len(q) >= WRITES_PER_MIN:
                return web.json_response({"error": "Слишком много действий, подожди минуту"}, status=429)
            q.append(t)
        try:
            return await handler(request)
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "Неверный запрос"}, status=400)

    @web.middleware
    async def headers(request: web.Request, handler):
        resp = await handler(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def err(msg: str, status: int = 400, **extra) -> web.Response:
        return web.json_response({"error": msg, **extra}, status=status)

    async def body(request: web.Request) -> dict:
        try:
            d = await request.json()
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    async def me(request: web.Request) -> web.Response:
        uid = request[UID]
        user = await db.get_user(uid)
        botname = (await bot.me()).username
        q = await searcher.quota(user)
        return web.json_response({
            "brand": cfg.brand, "user": {"id": uid, "name": user["first_name"] or "Профиль"},
            "quota": q, "limits": searcher.limits(q["premium"]),
            "subscribed": await gate.check(uid), "channel": await gate.link() if gate.enabled else "",
            "refs": {"count": user["refs"], "link": f"https://t.me/{botname}?start=ref_{uid}", "bonus": cfg.ref_bonus,
                     "invite_bonus": cfg.invite_bonus, "milestone": cfg.ref_milestone, "days": cfg.ref_milestone_days},
            "watch": [dict(r) for r in await db.watch_list(uid)],
            "plans": cfg.plans, "packs": cfg.packs, "demo": cfg.demo_payments, "demo_checker": searcher.checker.name == "demo",
        })

    async def sub_check(request: web.Request) -> web.Response:
        return web.json_response({"subscribed": await gate.confirm(request[UID])})

    async def search(request: web.Request) -> web.Response:
        uid = request[UID]
        if not await gate.check(uid):
            return err("Подпишись на канал", 403, code="subscribe")
        if any(j["uid"] == uid and j["status"] == "running" for j in jobs.values()):
            return err("Предыдущий поиск ещё идёт")
        data = await body(request)
        kind, arg = str(data.get("kind", "6")), str(data.get("arg", ""))[:32]
        user = await db.get_user(uid)
        if kind in PREMIUM_KINDS and not db.is_premium(user):
            return err("Доступно в Premium", 403, code="premium")
        jid = secrets.token_hex(6)
        job = jobs[jid] = {"uid": uid, "status": "running", "done": 0, "total": 0, "free": 0, "at": time.time()}

        async def progress(done: int, total: int, free: int) -> None:
            job.update(done=done, total=total, free=free)

        async def run() -> None:
            try:
                res = await searcher.run(uid, kind, arg, progress)
                job.update(status="done", result=res, done=res["total"], total=res["total"], free=len(res["free"]))
            except SearchError as e:
                job.update(status="error", code=e.code, detail=e.detail, retry_in=e.retry_in)
            except Exception:
                job.update(status="error", code="error")
        asyncio.create_task(run())
        for k in [k for k, j in jobs.items() if time.time() - j["at"] > JOB_TTL]:
            jobs.pop(k, None)
        return web.json_response({"job": jid})

    async def search_status(request: web.Request) -> web.Response:
        job = jobs.get(request.match_info["jid"])
        if not job or job["uid"] != request[UID]:
            return err("Поиск не найден", 404)
        out = {k: v for k, v in job.items() if k not in ("uid", "at")}
        if job["status"] != "running":
            out["quota"] = await searcher.quota(await db.get_user(request[UID]))
        return web.json_response(out)

    async def watch_add(request: web.Request) -> web.Response:
        uid = request[UID]
        name = normalize(str((await body(request)).get("name", "")))
        reason = problem(name)
        if reason:
            return err(f"Имя не подходит: {reason}")
        user = await db.get_user(uid)
        limit = searcher.limits(db.is_premium(user))["watch"]
        row = await db.cached(name, 10 ** 9)
        if not await db.watch_add(uid, name, row["status"] if row else None, limit):
            return err(f"Можно следить максимум за {limit} именами", code="watch_full")
        return web.json_response({"watch": [dict(r) for r in await db.watch_list(uid)]})

    async def watch_remove(request: web.Request) -> web.Response:
        uid = request[UID]
        await db.watch_remove(uid, normalize(str((await body(request)).get("name", ""))))
        return web.json_response({"watch": [dict(r) for r in await db.watch_list(uid)]})

    async def order(request: web.Request) -> web.Response:
        from bot.handlers.user import invoice_args
        item_id = str((await body(request)).get("item", ""))
        item = cfg.plan(item_id) or cfg.pack(item_id)
        if not item:
            return err("Нет такого товара")
        o = await db.create_order(request[UID], item)
        url = await bot.create_invoice_link(**invoice_args(cfg, item, o))
        return web.json_response({"id": o["id"], "url": url})

    async def order_status(request: web.Request) -> web.Response:
        o = await db.get_order(int(request.match_info["oid"]))
        if not o or o["user_id"] != request[UID]:
            return err("Заказ не найден", 404)
        return web.json_response({"status": o["status"]})

    async def demo_premium(request: web.Request) -> web.Response:
        if not cfg.demo_payments:
            return err("Недоступно", 403)
        o = await db.create_order(request[UID], cfg.plans[0])
        await db.pay_and_apply(o["id"], f"demo-{o['id']}")
        return web.json_response({"ok": True})

    async def index(request: web.Request) -> web.FileResponse:
        resp = web.FileResponse(STATIC / "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    async def root(request: web.Request) -> web.Response:
        raise web.HTTPFound("/app/")

    app = web.Application(middlewares=[headers, auth], client_max_size=16 * 1024)
    r = app.router
    r.add_get("/api/me", me)
    r.add_post("/api/sub/check", sub_check)
    r.add_post("/api/search", search)
    r.add_get(r"/api/search/{jid:[0-9a-f]{12}}", search_status)
    r.add_post("/api/watch", watch_add)
    r.add_post("/api/watch/remove", watch_remove)
    r.add_post("/api/order", order)
    r.add_get(r"/api/order/{oid:\d+}", order_status)
    r.add_post("/api/demo-premium", demo_premium)
    r.add_get("/app/", index)
    r.add_get("/", root)
    r.add_static("/app/static/", STATIC / "static", show_index=False)
    return app
