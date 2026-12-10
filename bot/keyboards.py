from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup as Kb
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup, WebAppInfo

from bot import texts
from bot.ui import DANGER, SUCCESS, btn, markup


def main() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=texts.BTN_FIND)],
                                         [KeyboardButton(text=texts.BTN_WATCH), KeyboardButton(text=texts.BTN_FRIENDS)],
                                         [KeyboardButton(text=texts.BTN_PREMIUM)]],
                               resize_keyboard=True, input_field_placeholder="Жми «Найти юзернейм»")


def result(name: str, status: str) -> Kb | None:
    rows = []
    if status == "fragment":
        rows.append([btn("Открыть на Fragment", "💎", url=f"https://fragment.com/username/{name}")])
    if status in ("taken", "fragment"):
        rows.append([btn("Следить", "🔔", callback_data=f"watch:{name}")])
    if status != "invalid":
        rows.append([btn("Похожие свободные", "✨", callback_data=f"similar:{name}")])
    return markup(*rows) if rows else None


def find_menu(premium: bool) -> Kb:
    lock = None if premium else "🔒"
    return markup([btn("6 символов", "✨", style=SUCCESS, callback_data="find:6"),
                   btn("По слову", "✏️", callback_data="find:word")],
                  [btn("5 символов", lock or "💎", callback_data="find:5"),
                   btn("По маске", lock or "🎯", callback_data="find:mask")])


def more() -> Kb:
    return markup([btn("Ещё", "🔄", style=SUCCESS, callback_data="find:again")])


def gen_menu() -> Kb:
    return find_menu(False)


def lengths(kind: str) -> Kb:
    return markup([btn(str(n), None, callback_data=f"len:{kind}:{n}") for n in (5, 6, 7, 8)])


def watch(rows) -> Kb | None:
    if not rows:
        return None
    return markup(*[[btn(f"Убрать @{r['name']}", "🗑", style=DANGER, callback_data=f"unwatch:{r['name']}")] for r in rows])


def plans(plans_: list[dict], demo: bool) -> Kb:
    rows = [[btn(f"{p['title']} · {p['stars']} ⭐" + (f"  {p['badge']}" if p.get("badge") else ""), "💎", style=SUCCESS,
                 callback_data=f"buy:{p['id']}")] for p in plans_]
    if demo:
        rows.append([btn("Включить на неделю (демо)", "🧪", callback_data="demo_premium")])
    return markup(*rows)


def premium_cta() -> Kb:
    return markup([btn("Подключить Premium", "💎", style=SUCCESS, callback_data="premium")])


def subscribe(link: str) -> Kb:
    return markup([btn("Подписаться", "🔔", style=SUCCESS, url=link)] if link else [],
                  [btn("Я подписался", "✅", callback_data="sub_check")])


def friends(link: str) -> Kb:
    from urllib.parse import quote
    share = f"https://t.me/share/url?url={quote(link)}&text={quote('Нашёл бота, который подбирает красивые свободные юзернеймы 👇')}"
    return markup([btn("Пригласить друга", "📣", style=SUCCESS, url=share)])


def store(plans_: list[dict], packs_: list[dict], demo: bool) -> Kb:
    rows = [[btn(f"Premium · {p['title']} · {p['stars']} ⭐" + (f"  {p['badge']}" if p.get("badge") else ""), "💎",
                 style=SUCCESS, callback_data=f"buy:{p['id']}")] for p in plans_]
    rows += [[btn(f"{p['title']} · {p['stars']} ⭐" + (f"  {p['badge']}" if p.get("badge") else ""), "⚡",
                  callback_data=f"buy:{p['id']}")] for p in packs_]
    if demo:
        rows.append([btn("Premium на неделю (демо)", "🧪", callback_data="demo_premium")])
    return markup(*rows)


def open_app(url: str, label: str = "Открыть приложение") -> Kb | None:
    return markup([btn(label, "🚀", style=SUCCESS, web_app=WebAppInfo(url=f"{url}/app/"))]) if url else None
