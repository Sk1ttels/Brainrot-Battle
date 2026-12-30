"""Спільне для всіх екранів: кнопки, форматування, показ повідомлень із картинками."""
import asyncio
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter,
)
from aiogram.types import (
    CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, Message,
)

ASSETS = Path(__file__).parent / "assets"
STEP_DELAY = 0.7  # пауза між кадрами анімацій
LINE = "━━━━━━━━━━━━━━"

_file_ids: dict[str, str] = {}  # картинка -> file_id, щоб не вивантажувати її щоразу


def coins(n: int) -> str:
    return f"{n:,}".replace(",", " ") + " 💵"


def btn(text: str, data: str, style: str | None = None) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data, style=style)


def kb(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


BACK = [btn("⬅️ Меню", "menu")]


def grid(buttons: list[tuple[str, InlineKeyboardButton]]) -> list[list[InlineKeyboardButton]]:
    """Приймає пари (ім'я, кнопка): короткі ставить по дві в ряд, довгі — окремо, щоб не обрізались."""
    rows, half = [], None
    for name, button in buttons:
        if len(name) > 13:
            rows.append([button])
        elif half is None:
            half = [button]
            rows.append(half)
        else:
            half.append(button)
            half = None
    return rows


def paged(items: list, page: int, link, size: int = 10) -> tuple[list, list[list[InlineKeyboardButton]]]:
    """Ділить список на сторінки. link(n) дає callback сторінки n. -> (видимі елементи, ряд ◀️ ▶️)"""
    pages = max(1, (len(items) + size - 1) // size)
    page = max(0, min(page, pages - 1))
    nav = [[btn("◀️", link((page - 1) % pages)), btn(f"{page + 1}/{pages}", "noop"),
            btn("▶️", link((page + 1) % pages))]] if pages > 1 else []
    return items[page * size:(page + 1) * size], nav


def bar(value: int, total: int, size: int = 10) -> str:
    done = value * size // total
    return "▰" * done + "▱" * (size - done)


def _photo(name: str):
    return _file_ids.get(name) or FSInputFile(ASSETS / f"{name}.jpg")


def _remember(name: str, res) -> None:
    if isinstance(res, Message) and res.photo:
        _file_ids[name] = res.photo[-1].file_id


async def send(bot: Bot, uid: int, image: str, text: str,
               markup: InlineKeyboardMarkup | None = None) -> None:
    _remember(image, await bot.send_photo(uid, _photo(image), caption=text, reply_markup=markup))


async def show(cq: CallbackQuery, image: str, text: str,
               markup: InlineKeyboardMarkup | None = None) -> None:
    """Перемальовує екран у тому ж повідомленні, а якщо не можна — надсилає нове."""
    for _ in range(3):
        try:
            if isinstance(cq.message, Message):
                media = InputMediaPhoto(media=_photo(image), caption=text)
                _remember(image, await cq.message.edit_media(media, reply_markup=markup))
            else:
                await send(cq.bot, cq.from_user.id, image, text, markup)
            return
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
        except TelegramBadRequest as e:
            if "not modified" in e.message:
                return
            await send(cq.bot, cq.from_user.id, image, text, markup)
            return


async def notify(bot: Bot, db, uid: int, text: str, markup: InlineKeyboardMarkup | None = None,
                 image: str | None = None) -> None:
    """Повідомлення іншому гравцю. Якщо він заблокував бота, просто запам'ятовуємо це."""
    try:
        if image:
            await send(bot, uid, image, text, markup)
        else:
            await bot.send_message(uid, text, reply_markup=markup)
    except TelegramForbiddenError:
        db.set_blocked(uid)
    except TelegramAPIError:
        pass
