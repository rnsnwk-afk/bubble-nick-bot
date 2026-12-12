from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any

from bot.ui import LINE, e

BTN_FIND, BTN_WATCH, BTN_PREMIUM, BTN_FRIENDS = "✨ Найти юзернейм", "👁 Слежка", "💎 Premium", "👥 Друзья"
BTN_GEN = BTN_FIND
STATUS = {"free": ("✅", "свободен"), "taken": ("❌", "занят"), "fragment": ("💎", "продаётся на Fragment"),
          "invalid": ("🚫", "недопустимое имя")}
KIND = {"channel": "канал", "group": "группа", "user": "аккаунт или бот"}


def h(t: Any) -> str:
    return escape(str(t or ""), quote=False)


def eta(sec: int) -> str:
    return f"~{sec} с" if sec < 90 else f"~{sec // 60} мин"


def welcome(cfg: Any, name: str, demo: bool) -> str:
    note = (f"\n\n{e('🧪')} <i>Демо-режим: проверочный аккаунт ещё не подключён, статусы примерные.</i>" if demo else "")
    return (f"{e('🔍')} <b>{h(cfg.brand)}</b>\n<i>поиск свободных юзернеймов в Telegram</i>\n{LINE}\n"
            f"Привет, <b>{h(name)}</b>! {e('👋')} Найду тебе новый красивый юзернейм, который ещё никто не занял.\n\n"
            f"{e('✨')} Бесплатно: <b>{cfg.free_searches} поиска в день</b>, ники из 6 символов и по твоему слову\n"
            f"{e('💎')} Premium: ники из <b>5 символов</b> и поиск <b>по маске</b>\n"
            f"{e('🔔')} Слежу за занятыми и напишу, когда имя освободится\n\n"
            f"Жми {BTN_FIND} {e('👇')}{note}")


HELP = (f"{e('ℹ️')} <b>Как пользоваться</b>\n{LINE}\n"
        f"• Пришли <code>@name</code>, <code>name</code> или ссылку t.me/name\n"
        f"• Список: <code>coffee, coffeehub, getcoffee</code> или файл .txt\n"
        f"• {BTN_FIND}: подберу красивые свободные ники\n"
        f"• {BTN_WATCH}: напишу, когда занятое имя освободится\n\n"
        f"Правила Telegram: 5–32 символа, латиница, цифры и _, начинается с буквы.")


def invalid(name: str, reason: str) -> str:
    return f"{e('🚫')} <code>{h(name)}</code> не подходит: {reason}."


def checking(name: str, queue: int, sec: int) -> str:
    q = f"\nВ очереди: {queue} · {eta(sec)}" if queue > 1 else ""
    return f"{e('⏳')} Проверяю <code>@{h(name)}</code>…{q}"


def result(name: str, status: str, owner: dict | None = None, cached: bool = False) -> str:
    icon, label = STATUS[status]
    lines = [f"{e(icon)} <b>@{h(name)}</b> {label}"]
    if status == "free":
        lines.append("Займи его: Настройки → Изменить профиль → Имя пользователя.")
    elif status == "taken" and owner:
        extra = f", {h(owner['extra'])}" if owner.get("extra") else ""
        lines.append(f"Принадлежит: {KIND[owner['kind']]} «{h(owner['title'])}»{extra}")
    elif status == "taken":
        lines.append("Возможно, это скрытый аккаунт, бот или зарезервированное имя.")
    elif status == "fragment":
        lines.append("Имя можно купить на аукционе Fragment за TON.")
    if cached:
        lines.append("<i>проверено недавно</i>")
    return "\n".join(lines)


def progress(done: int, total: int, free: int, sec: int) -> str:
    return f"{e('⏳')} Проверяю: <b>{done}</b> из {total} · свободно: <b>{free}</b>\n{eta(sec)} до конца"


def batch(results: dict[str, str], skipped: list[str], failed: int, only_free: bool = False) -> str:
    free = [n for n, s in results.items() if s == "free"]
    frag = [n for n, s in results.items() if s == "fragment"]
    taken = [n for n, s in results.items() if s in ("taken", "invalid")]
    out = [f"{e('✅')} <b>Свободно: {len(free)}</b>"]
    out += [f"<code>@{h(n)}</code>" for n in free] or ["пока ничего"]
    if frag and not only_free:
        out += ["", f"{e('💎')} <b>На Fragment: {len(frag)}</b>", ", ".join(f"@{h(n)}" for n in frag[:30])]
    if taken and not only_free:
        out += ["", f"{e('❌')} <b>Заняты: {len(taken)}</b>", ", ".join(f"@{h(n)}" for n in taken[:30])]
    if skipped:
        out += ["", f"{e('🚫')} Пропущены (не по правилам): {', '.join(h(n) for n in skipped[:15])}"]
    if failed:
        out += ["", f"{e('⏳')} Не успел проверить {failed}: сервис перегружен, попробуй позже (не списано)."]
    return "\n".join(out)


def find_menu(premium: bool) -> str:
    lock = "" if premium else f"\n\n{e('🔒')} 5 символов и маски открываются в {BTN_PREMIUM}."
    return (f"{e('✨')} <b>Найти юзернейм</b>\n{LINE}\nПодберу красивые варианты, проверю и покажу только свободные.\n\n"
            f"• <b>6 символов</b>: легко читаются, вроде <code>lorena</code>, <code>bakimo</code>\n"
            f"• <b>По слову</b>: coffee → coffeehub, getcoffee…\n"
            f"• <b>5 символов</b> {e('💎')}: редкие свободные и лоты Fragment\n"
            f"• <b>По маске</b> {e('💎')}: свой шаблон{lock}")


GEN_MENU = find_menu(False)
ASK_MASK = (f"{e('🎯')} <b>Маска</b>\nПришли шаблон длиной 5–32:\n"
            f"<code>*</code> любая буква · <code>C</code> согласная · <code>V</code> гласная · <code>#</code> цифра · остальное как есть\n\n"
            f"Примеры: <code>max**</code> → maxen, maxio · <code>CVCVC</code> → lorin, tumek · <code>neo##</code> → neo27")


def found(names: list[str], label: str, fragment: list[str] | tuple = ()) -> str:
    frag = ""
    if fragment:
        frag = (f"\n\n{e('💎')} <b>Можно купить на Fragment</b>\n"
                + "\n".join(f'<a href="https://fragment.com/username/{h(n)}">@{h(n)}</a>' for n in fragment))
    if not names:
        if fragment:
            return (f"{e('💡')} {label}: бесплатных нет. Короткие ники Telegram не отдаёт даром, "
                    f"а продаёт на аукционе Fragment. Эти доступны к покупке:{frag}")
        return f"{e('😔')} {label}: в этот раз всё занято. Жми «Ещё», подберу новые варианты."
    return (f"{e('✅')} <b>Свободны</b> · {label}\n{LINE}\n" + "\n".join(f"<code>@{h(n)}</code>" for n in names) +
            "\n\nНажми на ник, чтобы скопировать, и займи его: Настройки → Имя пользователя." + frag)


PREMIUM_ONLY = f"{e('💎')} Это доступно в Premium."
ASK_WORD = f"{e('✏️')} Пришли слово латиницей (бренд, имя, тема), например <code>coffee</code>."
ASK_LEN = f"{e('📏')} Какой длины?"


def limit_reached(cfg: Any, premium: bool) -> str:
    if premium:
        return f"{e('⏳')} Лимит Premium на сегодня ({cfg.premium_daily} проверок) исчерпан. Завтра снова можно."
    return (f"{e('⏳')} <b>Бесплатные проверки на сегодня закончились</b> ({cfg.free_daily}).\n"
            f"С Premium {cfg.premium_daily} в день, списки до {cfg.premium_batch} имён и слежка за {cfg.premium_watch} именами.")


def busy(retry_in: int = 0) -> str:
    when = f" примерно через {max(1, retry_in // 60)} мин" if retry_in else " через несколько минут"
    return f"{e('⏳')} Проверка сейчас на паузе из-за лимитов Telegram. Попробуй{when}, проверка не списана."


BUSY = busy()


def watch_list(rows, limit: int) -> str:
    if not rows:
        return (f"{e('👁')} <b>Слежка</b>\n{LINE}\nПока ни за кем не слежу. Проверь занятое имя и нажми «Следить» "
                f"или пришли <code>/watch name</code>.")
    lines = [f"• <code>@{h(r['name'])}</code> · {STATUS.get(r['last_status'] or 'taken', ('', '?'))[1]}" for r in rows]
    return f"{e('👁')} <b>Слежка</b> · {len(rows)} из {limit}\n{LINE}\n" + "\n".join(lines) + \
        "\n\nНапишу, как только имя освободится."


def watch_added(name: str) -> str:
    return f"{e('🔔')} Слежу за <code>@{h(name)}</code>: напишу, когда освободится."


def watch_full(limit: int) -> str:
    return f"{e('⚠️')} Можно следить максимум за {limit} именами. Убери лишнее или возьми Premium."


def freed(name: str) -> str:
    return (f"{e('🎉')} <b>@{h(name)} освободился!</b>\nЗанимай скорее: Настройки → Изменить профиль → Имя пользователя.\n"
            f"<code>@{h(name)}</code>")


def premium(cfg: Any, user) -> str:
    active = user["premium_until"] > datetime.now().timestamp()
    until = f"{e('💎')} Premium до <b>{datetime.fromtimestamp(user['premium_until']):%d.%m.%Y}</b>.\n\n" if active else ""
    return (f"{e('💎')} <b>Premium</b>\n{LINE}\n{until}"
            f"{e('⚡')} <b>{cfg.premium_daily}</b> проверок в день вместо {cfg.free_daily}\n"
            f"{e('📝')} Списки и генератор до <b>{cfg.premium_batch}</b> имён за раз\n"
            f"{e('🔔')} Слежка за <b>{cfg.premium_watch}</b> именами, проверка каждый час\n\nВыбери срок:")


def paid(o, user) -> str:
    return f"{e('🎉')} <b>Premium включён</b> до {datetime.fromtimestamp(user['premium_until']):%d.%m.%Y} · {o['stars']} ⭐"


def admin(st: dict, checker) -> str:
    import time
    pause = max(0, int(checker.paused_until - time.time()))
    return (f"{e('⚙️')} <b>Админ</b>\n{LINE}\n"
            f"Проверка: <b>{'аккаунт Telegram' if checker.name == 'telegram' else '🧪 демо'}</b>\n"
            f"Аккаунтов: {len(checker.backends)} · очередь: {checker.waiting} · проверок сегодня: {checker._done_today} из {checker.daily_cap}"
            f" · отсеяно по t.me: {checker.prefiltered}"
            f"{f' · пауза {pause} с' if pause else ''}\n"
            f"{e('👥')} Пользователей: <b>{st['users']}</b> · Premium: {st['premium']} · слежек: {st['watching']}\n"
            f"{e('📈')} Проверок сегодня (лимиты): {st['today']} · {e('💰')} за 30 дней: {st['stars30']} ⭐")


def searches(n: int) -> str:
    m10, m100 = n % 10, n % 100
    w = "поиск" if m10 == 1 and m100 != 11 else "поиска" if 2 <= m10 <= 4 and not 12 <= m100 <= 14 else "поисков"
    return f"{n} {w}"


# ---- searches, referrals, subscription ------------------------------------------------------------------------
def quota_line(q: dict) -> str:
    bonus = f" + {q['bonus']} бонусных" if q["bonus"] else ""
    return f"Поисков сегодня: <b>{q['left_today']}</b> из {q['per_day']}{bonus}"


def search_error(code: str, cfg: Any, detail: str = "", retry_in: int = 0) -> str:
    return {
        "limit": (f"{e('⏳')} <b>Поиски на сегодня закончились</b>.\nЗавтра снова {cfg.free_searches}, а ещё можно:\n"
                  f"• пригласить друга: +{searches(cfg.ref_bonus)} за каждого ({BTN_FRIENDS})\n"
                  f"• купить пакет поисков или Premium ({BTN_PREMIUM})"),
        "premium": PREMIUM_ONLY,
        "busy": busy(retry_in),
        "bad_mask": f"{e('⚠️')} Маска не подходит: {detail}.",
        "bad_word": f"{e('⚠️')} Пришли слово латиницей, например <code>coffee</code>.",
    }.get(code, f"{e('⚠️')} Не получилось, попробуй ещё раз.")


def subscribe(cfg: Any) -> str:
    return (f"{e('🔒')} <b>Подпишись на канал</b>, чтобы пользоваться ботом.\n"
            f"Это бесплатно, а после подписки сразу откроется поиск.")


SUB_MISSING = "Подписка не найдена. Подпишись и нажми ещё раз."
SUB_OK = f"{e('✅')} Спасибо за подписку! Поиск открыт."


def friends(cfg: Any, user, link: str) -> str:
    left = cfg.ref_milestone - user["refs"] % cfg.ref_milestone
    return (f"{e('👥')} <b>Друзья</b>\n{LINE}\n"
            f"За каждого друга, который придёт по твоей ссылке и подпишется на канал:\n"
            f"• тебе <b>+{searches(cfg.ref_bonus)}</b>, другу <b>+{searches(cfg.invite_bonus)}</b>\n"
            f"• каждые {cfg.ref_milestone} друзей: <b>{cfg.ref_milestone_days} дней Premium</b>\n\n"
            f"Приглашено: <b>{user['refs']}</b> · до Premium осталось: {left}\n"
            f"Бонусных поисков: <b>{user['bonus']}</b>\n\n"
            f"Твоя ссылка:\n<code>{h(link)}</code>")


def ref_credited(cfg: Any, res: dict) -> str:
    extra = f"\n{e('💎')} Это уже {res['refs']} друзей: тебе {cfg.ref_milestone_days} дней Premium!" if res["premium"] else ""
    return f"{e('🎉')} По твоей ссылке пришёл друг и подписался на канал: <b>+{searches(cfg.ref_bonus)}</b>.{extra}"


def invite_credited(cfg: Any) -> str:
    return f"{e('🎁')} Ты пришёл по приглашению: <b>+{searches(cfg.invite_bonus)}</b> в подарок."


def store(cfg: Any, user, q: dict) -> str:
    until = (f"{e('💎')} Premium до <b>{datetime.fromtimestamp(user['premium_until']):%d.%m.%Y}</b>.\n" if q["premium"] else "")
    return (f"{e('💎')} <b>Premium и пакеты</b>\n{LINE}\n{until}{quota_line(q)}\n\n"
            f"<b>Premium</b>: {cfg.premium_searches} поисков в день, ники из 5 символов, поиск по маске, "
            f"слежка за {cfg.premium_watch} именами.\n"
            f"<b>Пакеты</b>: разовые поиски без подписки, не сгорают.")
