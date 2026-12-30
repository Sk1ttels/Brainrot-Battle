"""Тести без мережі: Telegram замінено заглушкою. Запуск: pytest"""
import asyncio
import re
import sqlite3
from collections import Counter
from datetime import datetime, timedelta
from html import unescape

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.types import CallbackQuery, Chat, Message, Update, User

import admin
import battle
import bot as app
import db as db_module
import game
import ui
from db import DB, NotEnoughCoins


@pytest.fixture
def db(tmp_path):
    d = DB(str(tmp_path / "t.db"))
    d.touch(1, "Тест")
    yield d
    d.close()


def set_balance(db, n, uid=1):
    with db.c:
        db.c.execute("UPDATE users SET balance=? WHERE id=?", (n, uid))


@pytest.mark.parametrize("case", game.CASES.values(), ids=lambda c: c.id)
def test_case_economy(case):
    assert sum(case.chances.values()) == pytest.approx(100)
    ev = 0
    for rarity, pct in case.chances.items():
        items = game.items_of(rarity)
        ev += pct / 100 * sum(i.price for i in items) / len(items)
    assert 0.6 < ev / case.price < 0.95  # відкривати й продавати по колу невигідно


def test_roll_matches_chances():
    case, n = game.CASES["premium"], 20000
    got = Counter(game.roll(case).rarity for _ in range(n))
    for rarity, pct in case.chances.items():
        assert got[rarity] / n * 100 == pytest.approx(pct, abs=2)


def test_open_and_no_coins(db):
    case = game.CASES["basic"]
    for _ in range(5):
        db.open_case(1, case)
    with pytest.raises(NotEnoughCoins):
        db.open_case(1, case)
    u = db.user(1)
    assert (u["balance"], u["opened"], u["xp"]) == (0, 5, 50)
    assert sum(q for _, q in db.inventory(1)) == 5


def test_sell(db):
    set_balance(db, 10000)
    for _ in range(100):
        db.open_case(1, game.CASES["basic"])
    worth = sum(i.price * q for i, q in db.inventory(1))
    count, total = db.sell_duplicates(1)
    inv = db.inventory(1)
    assert count == 100 - len(inv) and all(q == 1 for _, q in inv)
    item = inv[0][0]
    assert db.sell_one(1, item) == item.price
    assert db.sell_one(1, item) == 0
    assert db.user(1)["balance"] == total + item.price
    assert db.user(1)["balance"] + sum(i.price for i, _ in db.inventory(1)) == worth


def test_bonus(db):
    now = 1_800_000_000
    assert db.claim_bonus(1, now) == 0
    assert db.claim_bonus(1, now + 60) == game.BONUS_COOLDOWN - 60
    assert db.claim_bonus(1, now + game.BONUS_COOLDOWN) == 0
    assert db.user(1)["balance"] == game.START_BALANCE + 2 * game.BONUS_AMOUNT


def test_progress_survives_restart(tmp_path):
    path = str(tmp_path / "p.db")
    d = DB(path)
    d.touch(1, "A")
    item, _ = d.open_case(1, game.CASES["basic"])
    d.close()
    d = DB(path)
    d.touch(1, "Нове ім'я")
    assert d.user(1)["balance"] == 400 and d.user(1)["name"] == "Нове ім'я"
    assert d.qty(1, item.id) == 1
    d.close()


def give_item(db, uid, item_id):
    with db.c:
        db._add_item(uid, item_id)


def test_old_database_is_upgraded(tmp_path):
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL,
            balance INTEGER NOT NULL CHECK(balance >= 0), xp INTEGER NOT NULL DEFAULT 0,
            opened INTEGER NOT NULL DEFAULT 0, last_bonus INTEGER NOT NULL DEFAULT 0,
            created INTEGER NOT NULL);
        CREATE TABLE inventory(user_id INTEGER NOT NULL, item_id TEXT NOT NULL,
            qty INTEGER NOT NULL, PRIMARY KEY(user_id, item_id));
        INSERT INTO users VALUES(7, 'Старий', 123, 70, 4, 0, 1);
        INSERT INTO inventory VALUES(7, 'lirili', 2);""")
    c.commit()
    c.close()
    for _ in range(2):  # друге відкриття теж не має нічого зламати
        d = DB(path)
        u = d.user(7)
        assert (u["balance"], u["opened"], u["wins"], u["streak"]) == (123, 4, 0, 0)
        assert d.qty(7, "lirili") == 2
        d.close()


def test_every_image_exists():
    names = {*game.ITEMS, *(f"case_{c}" for c in game.CASES), "menu", "cases", "inventory",
             "profile", "balance", "top", "battle", "daily", "friends", "trade"}
    assert not [n for n in names if not (ui.ASSETS / f"{n}.jpg").is_file()]


def test_fight_balance():
    weak, strong = game.ITEMS["lirili"], game.ITEMS["vacca"]
    assert all(game.fight(strong, weak).won for _ in range(300))
    wins = sum(game.fight(strong, strong).won for _ in range(4000))
    assert wins / 4000 == pytest.approx(0.5, abs=0.05)
    for item in game.ITEMS.values():
        r = game.fight(item, game.bot_enemy(item))
        assert (r.rounds[-1][0] > 0) == r.won and min(r.rounds[-1][:2]) == 0


def test_bot_fights_are_limited(db):
    item, earned = game.ITEMS["lirili"], 0
    for _ in range(game.FIGHTS_PER_DAY):
        earned += db.fight_bot(1, item)[2]
    assert db.fight_bot(1, item) is None
    u = db.user(1)
    assert u["fights"] == game.FIGHTS_PER_DAY and u["balance"] == game.START_BALANCE + earned


def test_pvp(db):
    for uid in (2, 3, 4):
        db.touch(uid, str(uid))
    a, b = game.ITEMS["tungtung"], game.ITEMS["bombardiro"]
    weak = game.ITEMS["lirili"]
    for uid, item in ((1, a), (2, b), (3, weak), (4, a)):
        give_item(db, uid, item.id)
    assert db.join_arena(1, a) is None and db.user(1)["balance"] == 400
    assert db.join_arena(1, a) is None and db.user(1)["balance"] == 400  # вдруге не списує
    assert db.join_arena(3, weak) is None  # надто слабкий для суперника
    foe, _, result = db.join_arena(2, b)
    assert foe == 1 and not db.in_arena(1)
    assert db.user(2)["balance"] == (600 if result.won else 400)
    assert db.user(1)["balance"] == (400 if result.won else 600)
    assert db.leave_arena(3) and not db.leave_arena(3) and db.user(3)["balance"] == 500
    # персонажа продали, поки заявка чекала: ставку повернуто, бою немає
    assert db.join_arena(4, a) is None
    with db.c:
        db._take_item(4, a.id)
    assert db.join_arena(2, b) is None and db.user(4)["balance"] == 500
    set_balance(db, 99, 3)
    with pytest.raises(NotEnoughCoins):
        db.join_arena(3, weak)


def test_streak(db, monkeypatch):
    day = datetime(2027, 1, 1).date()
    monkeypatch.setattr(db_module, "today", lambda: day)
    got = []
    for _ in range(9):
        got.append(db.claim_gift(1))
        assert db.claim_gift(1) == 0
        day += timedelta(days=1)
    assert got == [100, 200, 300, 400, 500, 600, 700, 700, 700]
    day += timedelta(days=1)
    assert db.claim_gift(1) == 100


def test_quests(db):
    assert db.claim_quest(1, "opened") == 0
    for _ in range(3):
        db.open_case(1, game.CASES["basic"])
    assert db.claim_quest(1, "opened") == 150 and db.claim_quest(1, "opened") == 0


def test_referral(db):
    db.touch(2, "Друг")
    assert not db.invite(2, 2) and not db.invite(2, 999)
    assert db.invite(2, 1) and not db.invite(2, 1)
    assert db.pay_inviter(2) is None and db.user(1)["balance"] == 500
    db.open_case(2, game.CASES["basic"])
    assert db.pay_inviter(2) == 1 and db.pay_inviter(2) is None
    assert db.user(1)["balance"] == 800 and db.friends(1) == (1, 1)


def test_trade(db):
    db.touch(2, "Друг")
    a, b = game.ITEMS["lirili"], game.ITEMS["trippi"]
    give_item(db, 1, a.id)
    give_item(db, 2, b.id)
    tid = db.new_trade(1, a)
    assert not db.offer_trade(tid, 1, a) and not db.offer_trade(tid, 2, a)
    assert db.offer_trade(tid, 2, b) and not db.offer_trade(tid, 2, b)
    assert not db.accept_trade(tid, 2, 2, b.id)  # погоджується лише власник
    assert not db.accept_trade(tid, 1, 2, "vacca")  # підміна предмета
    db.sell_one(2, b)
    assert not db.accept_trade(tid, 1, 2, b.id) and db.qty(1, a.id) == 1
    give_item(db, 2, b.id)
    assert db.accept_trade(tid, 1, 2, b.id) and not db.accept_trade(tid, 1, 2, b.id)
    assert [db.qty(1, a.id), db.qty(1, b.id), db.qty(2, a.id), db.qty(2, b.id)] == [0, 1, 1, 0]
    assert [bool(db.new_trade(1, b)) for _ in range(6)] == [True] * 5 + [False]


# ---------- увесь бот ----------

class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    async def make_request(self, bot, method, timeout=None):
        self.sent.append(method)
        name = type(method).__name__
        if name == "AnswerCallbackQuery":
            return True
        if name == "GetMe":
            return User(id=99, is_bot=True, first_name="B", username="test_bot")
        return Message(message_id=1, date=datetime.now(), chat=Chat(id=1, type="private")).as_(bot)

    async def close(self): ...

    async def stream_content(self, *a, **k):
        yield b""


class Client:
    """Гравець, що пише боту й тисне кнопки."""

    session = bot = dp = None

    def __init__(self, uid, name):
        self.user = User(id=uid, is_bot=False, first_name=name)
        self.chat = Chat(id=uid, type="private")

    async def _feed(self, **kw):
        start = len(Client.session.sent)
        await Client.dp.feed_update(Client.bot, Update(update_id=1, **kw))
        return [m for m in Client.session.sent[start:] if type(m).__name__ != "GetMe"]

    def message(self, text, **kw):
        return Message(message_id=1, date=datetime.now(), chat=self.chat, text=text,
                       from_user=self.user, **kw)

    async def say(self, text, **kw):
        return await self._feed(message=self.message(text, **kw))

    async def press(self, data):
        return await self._feed(callback_query=CallbackQuery(
            id="1", from_user=self.user, chat_instance="1", data=data, message=self.message("x")))


def body(m):
    media = getattr(m, "media", None)
    return (media.caption if media else None) or getattr(m, "caption", None) or getattr(m, "text", None) or ""


def buttons(m):
    markup = getattr(m, "reply_markup", None)
    return [b for row in markup.inline_keyboard for b in row] if markup else []


@pytest.fixture(scope="module")
def dispatcher():
    dp = Dispatcher()
    dp.include_router(app.root)  # роутер можна під'єднати лише один раз
    return dp


@pytest.fixture
def me(db, dispatcher, monkeypatch):
    monkeypatch.setattr(ui, "STEP_DELAY", 0)
    monkeypatch.setattr(admin, "SEND_DELAY", 0)
    dispatcher["db"], dispatcher["admins"] = db, {1}
    Client.session = FakeSession()
    Client.bot = Bot("1:test", session=Client.session,
                     default=DefaultBotProperties(parse_mode="HTML"))
    Client.dp = dispatcher
    return Client(1, "<Тест & Ко>")


def test_every_button(db, me):
    """Обходить бота, натискаючи кожну кнопку, що з'являється на екранах."""
    for uid in range(2, 15):
        db.touch(uid, f"<b>Гравець & {uid}" + "W" * 40)
        set_balance(db, 10**8, uid)
    set_balance(db, 10**7)
    for item in game.ITEMS:
        for _ in range(3):
            give_item(db, 1, item)

    async def run():
        for text in ("/start", "/start ref_1", "/start ref_x", "/start trade_none", "/menu", "/cases",
                     "/inventory", "/profile", "/balance", "/top", "/battle", "/daily", "/admin", "hi"):
            assert len(await me.say(text)) == 1, text
        done, i, sent = set(), 0, Client.session.sent
        while i < len(sent):
            m = sent[i]
            i += 1
            text, kind = body(m), type(m).__name__
            limit = {"AnswerCallbackQuery": 200, "SendMessage": 4096}.get(kind, 1024)
            assert len(unescape(re.sub(r"<[^>]+>", "", text))) <= limit, text
            assert "<Тест" not in text and "<b>Гравець" not in text
            if kind != "AnswerCallbackQuery":
                assert text.count("<b>") == text.count("</b>")
            for b in buttons(m):
                if not b.callback_data:
                    assert b.url.startswith("https://t.me/share/url?")
                    continue
                assert len(b.callback_data.encode()) <= 64
                kind = b.callback_data.split(":")[0]
                # id обмінів випадкові, тож без цього обхід був би нескінченним
                key = kind if kind in ("tview", "tdel") else b.callback_data
                if key not in done:
                    done.add(key)
                    assert await me.press(b.callback_data), b.callback_data
        assert {d.split(":")[0] for d in done} >= {
            "menu", "cases", "case", "open", "inv", "item", "arena", "sell", "selldup", "profile", "balance",
            "top", "bonus", "noop", "battle", "fighter", "pve", "pvp", "leave", "daily", "gift",
            "quest", "friends", "trades", "tpick", "tnew", "tview", "tdel"}

    asyncio.run(run())


def test_double_tap(db, me, monkeypatch):
    # З нульовою паузою перший кейс інколи встигає закритися до другого натискання.
    monkeypatch.setattr(ui, "STEP_DELAY", 0.02)
    give_item(db, 1, "lirili")

    async def run():
        await asyncio.gather(me.press("open:basic"), me.press("open:basic"))
        assert db.user(1)["opened"] == 1
        await asyncio.gather(me.press("pve:lirili"), me.press("pve:lirili"))
        assert db.user(1)["fights"] == 1
        assert not app.opening and not battle.fighting
        set_balance(db, 0)
        sent = await me.press("open:basic")
        assert len(sent) == 1 and sent[0].show_alert

    asyncio.run(run())


def test_two_players(db, me):
    """Запрошення, обмін і бій між двома гравцями через справжні кнопки."""
    friend = Client(2, "Друг")
    give_item(db, 1, "lirili")

    async def run():
        await friend.say("/start ref_1")
        assert db.user(2)["balance"] == 800
        await friend.press("open:basic")
        assert db.user(1)["balance"] == 800
        give_item(db, 2, "trippi")

        sent = await me.press("tnew:lirili")
        tid = re.search(r"trade_(\w+)", body(sent[-1]))[1]
        page = (await friend.say(f"/start trade_{tid}"))[-1]
        assert (await friend.press(f"tsee:{tid}:0"))[-1]
        assert any(b.callback_data == f"toffer:{tid}:trippi" for b in buttons(page))
        offer = (await friend.press(f"toffer:{tid}:trippi"))[-1]
        assert offer.chat_id == 1
        before = db.qty(1, "trippi")
        await me.press(buttons(offer)[0].callback_data)
        assert db.qty(1, "trippi") == before + 1 and db.qty(1, "lirili") == 0

        give_item(db, 2, "trippi")
        await friend.press("pvp:trippi")
        assert db.in_arena(2)
        sent = await me.press("pvp:trippi")
        assert sent[-1].chat_id == 2 and not db.in_arena(2)
        assert db.user(1)["wins"] + db.user(2)["wins"] == 1

    asyncio.run(run())


def test_admin(db, me):
    other = Client(2, "Чужий")

    async def run():
        await other.say("/start")
        for text in ("/admin", "/give 2 1000", "/broadcast"):
            assert "BRAINROT ARENA" in body((await other.say(text))[0])  # просто меню
        await other.press("bc:1")
        assert db.user(2)["balance"] == 500
        assert not [m for m in Client.session.sent if type(m).__name__ == "CopyMessage"]

        await me.say("/give 2 1000")
        assert db.user(2)["balance"] == 1500
        await me.say("/give 2 -99999")
        assert db.user(2)["balance"] == 0
        for bad in ("/give", "/give x y", "/give 999 5", "/give 2 99999999999999999999"):
            assert len(await me.say(bad)) == 1

        ask = (await me.say("/broadcast", reply_to_message=me.message("Новина")))[0]
        sent = await me.press(buttons(ask)[0].callback_data)
        assert [m.chat_id for m in sent if type(m).__name__ == "CopyMessage"] == [1, 2]

    asyncio.run(run())


def test_pages_cover_every_character():
    items, seen, page = list(game.ITEMS), [], 0
    while True:
        visible, nav = ui.paged(items, page, str)
        seen += visible
        page = int(nav[0][2].callback_data)
        if not page:
            break
    assert seen == items and len({i.name for i in game.ITEMS.values()}) == len(items)
    assert ui.paged(items[:5], 7, str) == (items[:5], [])


def test_long_names_get_own_row():
    rows = ui.grid([(i.name, ui.btn(i.name, i.id)) for i in game.ITEMS.values()])
    assert sum(map(len, rows)) == len(game.ITEMS)
    assert all(len(r) == 1 or max(len(b.text) for b in r) <= 13 for r in rows)
