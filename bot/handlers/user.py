from __future__ import annotations

import asyncio
import hmac
import io
import time
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, LabeledPrice, Message, PreCheckoutQuery

from bot import keyboards as kb
from bot import texts
from bot.config import Config
from bot.db import Database
from bot.services import tme
from bot.services.checker import Checker, CheckerBusy
from bot.services.gate import Gate
from bot.services.names import mask_problem, normalize, parse_list, problem
from bot.services.search import PREMIUM_KINDS, Searcher, SearchError
from bot.services.tg import tg_call

router = Router(name="user")
router.message.filter(F.chat.type == "private")
BANNER = Path(__file__).resolve().parent.parent / "assets" / "welcome.png"
_banner: tuple[float, str] | None = None
PROGRESS_EVERY = 2.0
_busy: set[int] = set()                  # one search/list per user at a time
_last: dict[int, tuple[str, str]] = {}   # user → last search for «Ещё»


class Gen(StatesGroup):
    word = State()
    mask = State()


async def _user(obj, db: Database):
    u = obj.from_user
    return await db.upsert_user(u.id, u.username, u.first_name)


async def ref_link(bot: Bot, uid: int) -> str:
    me = await bot.me()
    return f"https://t.me/{me.username}?start=ref_{uid}"


async def gated(message: Message, uid: int, gate: Gate) -> bool:
    """True if the user may continue; otherwise sends the subscribe prompt."""
    if await gate.check(uid):
        return True
    await message.answer(texts.subscribe(gate.cfg), reply_markup=kb.subscribe(await gate.link()))
    return False


def _as_user(cb: CallbackQuery) -> Message:
    """Callback messages are sent by the bot; searches need to know the real user."""
    return cb.message.model_copy(update={"from_user": cb.from_user}).as_(cb.bot)


# ---- start, subscription --------------------------------------------------------------------------------------
@router.message(CommandStart())
async def start(message: Message, command: CommandObject, db: Database, cfg: Config, checker: Checker, gate: Gate,
                state: FSMContext) -> None:
    await state.clear()
    u = message.from_user
    arg = command.args or ""
    ref = int(arg[4:]) if arg.startswith("ref_") and arg[4:].isdigit() else None
    await db.new_user_with_ref(u.id, u.username, u.first_name, ref)
    await _user(message, db)
    text = texts.welcome(cfg, u.first_name or "друг", checker.name == "demo")
    global _banner
    sent = False
    if BANNER.exists():
        mtime = BANNER.stat().st_mtime
        cached = _banner[1] if _banner and _banner[0] == mtime else None
        try:
            m = await message.answer_photo(cached or FSInputFile(BANNER), caption=text, reply_markup=kb.main())
            _banner = (mtime, m.photo[-1].file_id)
            sent = True
        except TelegramBadRequest:
            _banner = None
    if not sent:
        await message.answer(text, reply_markup=kb.main())
    if await gate.is_subscribed(u.id, fresh=True):
        await gate.confirm(u.id)                         # already subscribed: credit a pending referral now
        if cfg.webapp_url:
            await message.answer(f"{texts.e('🚀')} Всё то же самое в удобном приложении:",
                                 reply_markup=kb.open_app(cfg.webapp_url))
    else:
        await message.answer(texts.subscribe(cfg), reply_markup=kb.subscribe(await gate.link()))


@router.callback_query(F.data == "sub_check")
async def sub_check(cb: CallbackQuery, gate: Gate) -> None:
    if await gate.confirm(cb.from_user.id):
        await cb.answer("Готово!")
        await tg_call(lambda: cb.message.edit_text(texts.SUB_OK), "sub ok")
    else:
        await cb.answer(texts.SUB_MISSING, show_alert=True)


@router.message(Command("help"))
async def help_(message: Message) -> None:
    await message.answer(texts.HELP, reply_markup=kb.main())


# ---- find (the main feature) ------------------------------------------------------------------------------------
@router.message(Command("gen", "find"))
@router.message(F.text == texts.BTN_FIND)
async def find_menu(message: Message, db: Database, searcher: Searcher, gate: Gate, state: FSMContext) -> None:
    await state.clear()
    user = await _user(message, db)
    if not await gated(message, user["user_id"], gate):
        return
    q = await searcher.quota(user)
    await message.answer(texts.find_menu(q["premium"]) + "\n\n" + texts.quota_line(q),
                         reply_markup=kb.find_menu(q["premium"]))


async def run_find(message: Message, uid: int, kind: str, arg: str, db: Database, cfg: Config, searcher: Searcher,
                   gate: Gate) -> None:
    if not await gated(message, uid, gate):
        return
    if uid in _busy:
        await message.answer(f"{texts.e('⏳')} Подожди, предыдущий поиск ещё идёт.")
        return
    _busy.add(uid)
    msg = await message.answer(f"{texts.e('⏳')} Подбираю варианты…")
    last = [0.0]

    async def progress(done: int, total: int, free: int) -> None:
        if time.monotonic() - last[0] > PROGRESS_EVERY:
            last[0] = time.monotonic()
            await tg_call(lambda: msg.edit_text(texts.progress(done, total, free, searcher.checker.eta(total - done))),
                          "progress")
    try:
        res = await searcher.run(uid, kind, arg, progress)
    except SearchError as e:
        markup = kb.store(cfg.plans, cfg.packs, cfg.demo_payments) if e.code in ("limit", "premium") else None
        await tg_call(lambda: msg.edit_text(texts.search_error(e.code, cfg, e.detail, e.retry_in), reply_markup=markup),
                      "search error")
        if e.code == "limit":
            user = await db.get_user(uid)
            link = await ref_link(message.bot, uid)
            await message.answer(texts.friends(cfg, user, link), reply_markup=kb.friends(link))
        return
    finally:
        _busy.discard(uid)
    _last[uid] = (kind, arg)
    text = texts.found(res["free"], res["label"], res.get("fragment", ()))
    if res["failed"]:
        text += f"\n\n{texts.e('⏳')} Не успел проверить {res['failed']}: пауза Telegram."
    q = await searcher.quota(await db.get_user(uid))
    await tg_call(lambda: msg.edit_text(text + "\n\n" + texts.quota_line(q), reply_markup=kb.more()), "found")


@router.callback_query(F.data.startswith("find:"))
async def find_pick(cb: CallbackQuery, db: Database, cfg: Config, searcher: Searcher, gate: Gate,
                    state: FSMContext) -> None:
    user = await _user(cb, db)
    premium = db.is_premium(user)
    kind = cb.data[5:]
    if kind == "again":
        kind, arg = _last.get(cb.from_user.id, ("6", ""))
        if kind in PREMIUM_KINDS and not premium:
            kind, arg = "6", ""
        await cb.answer("Ищу ещё…")
        await run_find(_as_user(cb), cb.from_user.id, kind, arg, db, cfg, searcher, gate)
        return
    if kind in PREMIUM_KINDS and not premium:
        await cb.answer(texts.PREMIUM_ONLY, show_alert=True)
        q = await searcher.quota(user)
        await cb.message.answer(texts.store(cfg, user, q), reply_markup=kb.store(cfg.plans, cfg.packs, cfg.demo_payments))
        return
    await cb.answer()
    if kind == "word":
        await state.set_state(Gen.word)
        await cb.message.answer(texts.ASK_WORD)
    elif kind == "mask":
        await state.set_state(Gen.mask)
        await cb.message.answer(texts.ASK_MASK)
    else:
        await run_find(_as_user(cb), cb.from_user.id, kind, "", db, cfg, searcher, gate)


@router.message(Gen.word)
async def find_word(message: Message, db: Database, cfg: Config, searcher: Searcher, gate: Gate,
                    state: FSMContext) -> None:
    await state.clear()
    await _user(message, db)
    await run_find(message, message.from_user.id, "word", normalize(message.text or "")[:24], db, cfg, searcher, gate)


@router.message(Gen.mask)
async def find_mask(message: Message, db: Database, cfg: Config, searcher: Searcher, gate: Gate,
                    state: FSMContext) -> None:
    mask = "".join(ch if ch in "CV" else ch.lower() for ch in (message.text or "").strip().lstrip("@"))
    reason = mask_problem(mask)
    if reason:
        await message.answer(f"{texts.e('⚠️')} Маска не подходит: {reason}. Попробуй ещё раз.")
        return
    await state.clear()
    await run_find(message, message.from_user.id, "mask", mask, db, cfg, searcher, gate)


@router.callback_query(F.data.startswith("similar:"))
async def similar(cb: CallbackQuery, db: Database, cfg: Config, searcher: Searcher, gate: Gate) -> None:
    await _user(cb, db)
    await cb.answer("Подбираю похожие…")
    await run_find(_as_user(cb), cb.from_user.id, "word", cb.data[8:], db, cfg, searcher, gate)


# ---- checking names sent as text (single or list) ------------------------------------------------------------------
async def check_one(message: Message, name: str, db: Database, searcher: Searcher, checker: Checker) -> None:
    reason = problem(name)
    if reason:
        await message.answer(texts.invalid(name, reason))
        return
    user = await _user(message, db)
    lim = searcher.limits(db.is_premium(user))
    if not await db.take(user["user_id"], 1, lim["checks"]):
        await message.answer(texts.limit_reached(searcher.cfg, db.is_premium(user)))
        return
    wait = await message.answer(texts.checking(name, checker.waiting + 1, checker.eta(1)))
    try:
        status, cached = await checker.check(name, priority=0)
    except CheckerBusy as e:
        await db.give_back(user["user_id"], 1)
        await tg_call(lambda: wait.edit_text(texts.busy(e.retry_in)), "busy edit")
        return
    except Exception:
        await db.give_back(user["user_id"], 1)
        await tg_call(lambda: wait.edit_text(texts.BUSY), "error edit")
        return
    owner = await tme.owner(name) if status == "taken" else None
    await tg_call(lambda: wait.edit_text(texts.result(name, status, owner, cached), reply_markup=kb.result(name, status)),
                  "result edit")


async def check_list(message: Message, names: list[str], db: Database, searcher: Searcher, checker: Checker) -> None:
    uid = message.from_user.id
    if uid in _busy:
        await message.answer(f"{texts.e('⏳')} Подожди, предыдущий список ещё проверяется.")
        return
    user = await db.get_user(uid)
    lim = searcher.limits(db.is_premium(user))
    skipped = [n for n in names if problem(n)]
    todo = [n for n in names if not problem(n)][:lim["batch"]]
    if not todo:
        await message.answer(texts.batch({}, skipped, 0))
        return
    granted = await db.take(uid, len(todo), lim["checks"])
    if not granted:
        await message.answer(texts.limit_reached(searcher.cfg, db.is_premium(user)))
        return
    todo = todo[:granted]
    _busy.add(uid)
    results: dict[str, str] = {}
    failed = 0
    msg = await message.answer(texts.progress(0, len(todo), 0, checker.eta(len(todo))))
    try:
        async def one(name: str):
            try:
                return name, (await checker.check(name, priority=1))[0]
            except Exception:
                return name, None
        for fut in asyncio.as_completed([one(n) for n in todo]):
            name, status = await fut
            if status is None:
                failed += 1
            else:
                results[name] = status
    finally:
        _busy.discard(uid)
    await db.give_back(uid, failed)
    await tg_call(lambda: msg.edit_text(texts.batch(results, skipped, failed)), "batch result")


@router.message(F.document)
async def from_file(message: Message, bot: Bot, db: Database, searcher: Searcher, checker: Checker, gate: Gate) -> None:
    await _user(message, db)
    if not await gated(message, message.from_user.id, gate):
        return
    d = message.document
    if not (d.file_name or "").lower().endswith(".txt") or (d.file_size or 0) > 200_000:
        await message.answer(f"{texts.e('📎')} Пришли список в файле .txt (до 200 КБ).")
        return
    buf = io.BytesIO()
    await bot.download(d.file_id, destination=buf)
    await check_list(message, parse_list(buf.getvalue().decode("utf-8", errors="ignore"), 1000), db, searcher, checker)


# ---- friends ------------------------------------------------------------------------------------------------------------
@router.message(Command("ref", "friends"))
@router.message(F.text == texts.BTN_FRIENDS)
async def friends(message: Message, bot: Bot, db: Database, cfg: Config) -> None:
    user = await _user(message, db)
    link = await ref_link(bot, user["user_id"])
    await message.answer(texts.friends(cfg, user, link), reply_markup=kb.friends(link))


# ---- watch list -------------------------------------------------------------------------------------------------------
@router.message(Command("watch"))
async def watch_cmd(message: Message, command: CommandObject, db: Database, searcher: Searcher) -> None:
    user = await _user(message, db)
    if command.args:
        name = normalize(command.args.split()[0])
        reason = problem(name)
        if reason:
            await message.answer(texts.invalid(name, reason))
            return
        await _watch(message, user, name, db, searcher)
        return
    await watch_list(message, db, searcher)


@router.message(F.text == texts.BTN_WATCH)
async def watch_list(message: Message, db: Database, searcher: Searcher) -> None:
    user = await _user(message, db)
    limit = searcher.limits(db.is_premium(user))["watch"]
    rows = await db.watch_list(user["user_id"])
    await message.answer(texts.watch_list(rows, limit), reply_markup=kb.watch(rows))


async def _watch(message: Message, user, name: str, db: Database, searcher: Searcher) -> None:
    limit = searcher.limits(db.is_premium(user))["watch"]
    row = await db.cached(name, 10 ** 9)
    if await db.watch_add(user["user_id"], name, row["status"] if row else None, limit):
        await message.answer(texts.watch_added(name))
    else:
        await message.answer(texts.watch_full(limit), reply_markup=kb.premium_cta())


@router.callback_query(F.data.startswith("watch:"))
async def watch_cb(cb: CallbackQuery, db: Database, searcher: Searcher) -> None:
    user = await _user(cb, db)
    await cb.answer()
    await _watch(cb.message, user, cb.data[6:], db, searcher)


@router.callback_query(F.data.startswith("unwatch:"))
async def unwatch(cb: CallbackQuery, db: Database, searcher: Searcher) -> None:
    user = await _user(cb, db)
    await db.watch_remove(user["user_id"], cb.data[8:])
    limit = searcher.limits(db.is_premium(user))["watch"]
    rows = await db.watch_list(user["user_id"])
    await cb.answer("Убрано")
    await tg_call(lambda: cb.message.edit_text(texts.watch_list(rows, limit), reply_markup=kb.watch(rows)), "unwatch edit")


# ---- store: Premium and packs -------------------------------------------------------------------------------------------
@router.message(Command("premium"))
@router.message(F.text == texts.BTN_PREMIUM)
async def premium(message: Message, db: Database, cfg: Config, searcher: Searcher) -> None:
    user = await _user(message, db)
    await message.answer(texts.store(cfg, user, await searcher.quota(user)),
                         reply_markup=kb.store(cfg.plans, cfg.packs, cfg.demo_payments))


@router.callback_query(F.data == "premium")
async def premium_cb(cb: CallbackQuery, db: Database, cfg: Config, searcher: Searcher) -> None:
    user = await _user(cb, db)
    await cb.message.answer(texts.store(cfg, user, await searcher.quota(user)),
                            reply_markup=kb.store(cfg.plans, cfg.packs, cfg.demo_payments))
    await cb.answer()


def invoice_args(cfg: Config, item: dict, o: dict) -> dict:
    desc = (f"{cfg.premium_searches} поисков в день, 5 символов, маски и слежка на {item['days']} дн." if item.get("days")
            else f"{item['searches']} поисков юзернеймов, не сгорают")
    title = f"Premium · {item['title']}" if item.get("days") else item["title"]
    return {"title": f"{cfg.brand} · {title}"[:32], "description": desc, "payload": f"o:{o['id']}:{o['token']}",
            "currency": "XTR", "prices": [LabeledPrice(label=title[:32], amount=item["stars"])]}


@router.callback_query(F.data.startswith("buy:"))
async def buy(cb: CallbackQuery, db: Database, cfg: Config) -> None:
    item = cfg.plan(cb.data[4:]) or cfg.pack(cb.data[4:])
    if not item:
        return await cb.answer()
    await _user(cb, db)
    o = await db.create_order(cb.from_user.id, item)
    await cb.message.answer_invoice(provider_token="", **invoice_args(cfg, item, o))
    await cb.answer()


@router.callback_query(F.data == "demo_premium")
async def demo_premium(cb: CallbackQuery, db: Database, cfg: Config) -> None:
    if not cfg.demo_payments:
        return await cb.answer()
    await _user(cb, db)
    o = await db.create_order(cb.from_user.id, cfg.plans[0])
    await db.pay_and_apply(o["id"], f"demo-{o['id']}")
    await cb.answer("Premium включён (демо)")
    await cb.message.answer(texts.paid(o, await db.get_user(cb.from_user.id)))


async def _order(db: Database, payload: str):
    try:
        _, oid, token = payload.split(":")
        o = await db.get_order(int(oid))
    except (ValueError, TypeError):
        return None
    return o if o and hmac.compare_digest(o["token"], token) else None


@router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery, db: Database) -> None:
    o = await _order(db, q.invoice_payload)
    err = None
    if not o or o["user_id"] != q.from_user.id:
        err = "Счёт не найден. Открой магазин заново."
    elif o["status"] != "pending":
        err = "Этот счёт уже оплачен."
    elif q.currency != "XTR" or q.total_amount != o["stars"]:
        err = "Сумма не совпадает. Открой магазин заново."
    await q.answer(ok=err is None, error_message=err)


@router.message(F.successful_payment)
async def paid(message: Message, db: Database, cfg: Config) -> None:
    p = message.successful_payment
    o = await _order(db, p.invoice_payload)
    if o and o["user_id"] == message.from_user.id and p.total_amount == o["stars"] and p.currency == "XTR" \
            and await db.pay_and_apply(o["id"], p.telegram_payment_charge_id):
        user = await db.get_user(message.from_user.id)
        await message.answer(texts.paid(o, user) if o["days"] else
                             f"{texts.e('🎉')} Начислено <b>{o['searches']} поисков</b>. Бонусных теперь: {user['bonus']}.")
        for aid in cfg.admin_ids:
            await tg_call(lambda aid=aid: message.bot.send_message(aid, f"💰 Заказ #{o['id']}: {o['plan_id']} · {o['stars']} ⭐"),
                          "sale")


@router.message(Command("admin"))
async def admin(message: Message, db: Database, cfg: Config, checker: Checker) -> None:
    if message.from_user.id in cfg.admin_ids:
        await message.answer(texts.admin(await db.stats(), checker))


@router.message(Command("paysupport"))
async def paysupport(message: Message, cfg: Config) -> None:
    who = f"@{cfg.support_username}" if cfg.support_username else "администратору бота"
    await message.answer(f"По вопросам оплаты и возвратов напиши {who} и укажи дату платежа.")


# ---- free text: one name or a list (last: buttons and states above win) ------------------------------------------------
@router.message(F.text & ~F.text.startswith("/"))
async def text(message: Message, db: Database, searcher: Searcher, checker: Checker, gate: Gate) -> None:
    await _user(message, db)
    if not await gated(message, message.from_user.id, gate):
        return
    names = parse_list(message.text, 1000)
    if not names:
        await message.answer(texts.HELP)
    elif len(names) == 1:
        await check_one(message, names[0], db, searcher, checker)
    else:
        await check_list(message, names, db, searcher, checker)
