"""Адмінка: лише для ID, записаних у ADMIN_IDS у файлі .env."""
import asyncio

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message, TelegramObject

from db import DB
from ui import LINE, btn, coins, kb, notify

router = Router()
SEND_DELAY = 0.05  # ~20 повідомлень на секунду, ліміт Telegram — 30


def is_admin(event: TelegramObject, admins: set[int]) -> bool:
    return event.from_user.id in admins


router.message.filter(is_admin)
router.callback_query.filter(is_admin)


@router.message(Command("admin"))
async def cmd_admin(m: Message, db: DB):
    s = db.stats()
    await m.answer(
        f"🛠 <b>АДМІНКА</b>\n{LINE}\n"
        f"👥 Гравців: <b>{s['users']}</b> (+{s['new']} за добу)\n"
        f"🔥 Грали сьогодні: <b>{s['active']}</b>\n"
        f"🚫 Заблокували бота: <b>{s['blocked']}</b>\n"
        f"🎁 Відкрито кейсів: <b>{s['opened']}</b>\n"
        f"⚔️ Боїв зіграно: <b>{s['fights']}</b>\n"
        f"💰 Монет у гравців: <b>{coins(s['coins'])}</b>\n\n"
        "<b>Команди:</b>\n"
        "<code>/give ID кількість</code> — видати монети (з мінусом — забрати). "
        "ID гравець бачить у своєму профілі.\n"
        "<code>/broadcast</code> — розсилка: напиши боту повідомлення "
        "(можна з фото) і дай на нього відповідь цією командою."
    )


@router.message(Command("give"))
async def cmd_give(m: Message, command: CommandObject, db: DB):
    try:
        uid, amount = (int(x) for x in (command.args or "").split())
        if abs(amount) > 10**9 or not 0 < uid < 2**52:
            raise ValueError
    except ValueError:
        await m.answer("Формат: <code>/give ID кількість</code>")
        return
    if not db.give(uid, amount):
        await m.answer("Такого гравця немає.")
        return
    await m.answer(f"✅ Готово. Баланс гравця: <b>{coins(db.user(uid)['balance'])}</b>")
    if amount > 0:
        await notify(m.bot, db, uid, f"🎁 Адміністратор подарував тобі <b>{coins(amount)}</b>!")


@router.message(Command("broadcast"))
async def cmd_broadcast(m: Message, db: DB):
    if not m.reply_to_message:
        await m.answer("Дай цю команду відповіддю на повідомлення, яке треба розіслати.")
        return
    mid = m.reply_to_message.message_id
    await m.answer(f"Розіслати це повідомлення гравцям: <b>{len(db.recipients())}</b>?",
                   reply_markup=kb([btn("📢 Розіслати", f"bc:{mid}", "danger"),
                                    btn("Скасувати", "bcno")]))


@router.callback_query(F.data == "bcno")
async def cb_no(cq: CallbackQuery):
    await cq.answer()
    await cq.message.edit_text("Розсилку скасовано.")


@router.callback_query(F.data.startswith("bc:"))
async def cb_broadcast(cq: CallbackQuery, db: DB):
    await cq.answer()
    # Кнопка зникає до початку розсилки, тож двічі її не запустити.
    await cq.message.edit_text("📢 Розсилаю…")
    sent, failed = await broadcast(cq.bot, db, cq.from_user.id, int(cq.data.split(":")[1]))
    await cq.message.edit_text(f"✅ Надіслано: <b>{sent}</b>, не доставлено: <b>{failed}</b>")


async def broadcast(bot: Bot, db: DB, chat: int, mid: int) -> tuple[int, int]:
    sent = failed = 0
    for uid in db.recipients():
        for _ in range(3):
            try:
                await bot.copy_message(uid, chat, mid)
                sent += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
            except TelegramForbiddenError:
                db.set_blocked(uid)
                failed += 1
                break
            except TelegramAPIError:
                failed += 1
                break
        else:
            failed += 1
        await asyncio.sleep(SEND_DELAY)
    return sent, failed
