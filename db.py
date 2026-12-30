"""Збереження прогресу в SQLite.

Методи синхронні навмисно: запити займають мілісекунди, а кожна операція
виконується цілком, без втручання інших натискань.
"""
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import game


TZ = ZoneInfo("Europe/Kyiv")
NEW_COLUMNS = {
    "wins": "INTEGER NOT NULL DEFAULT 0",
    "fights": "INTEGER NOT NULL DEFAULT 0",
    "streak": "INTEGER NOT NULL DEFAULT 0",
    "last_daily": "TEXT NOT NULL DEFAULT ''",
    "invited_by": "INTEGER",
    "invite_paid": "INTEGER NOT NULL DEFAULT 0",
    "blocked": "INTEGER NOT NULL DEFAULT 0",
}


class NotEnoughCoins(Exception):
    pass


def today() -> date:
    return datetime.now(TZ).date()


class DB:
    def __init__(self, path: str):
        self.c = sqlite3.connect(path)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                balance INTEGER NOT NULL CHECK(balance >= 0),
                xp INTEGER NOT NULL DEFAULT 0,
                opened INTEGER NOT NULL DEFAULT 0,
                last_bonus INTEGER NOT NULL DEFAULT 0,
                created INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS inventory(
                user_id INTEGER NOT NULL REFERENCES users(id),
                item_id TEXT NOT NULL,
                qty INTEGER NOT NULL CHECK(qty > 0),
                PRIMARY KEY(user_id, item_id)
            );
            CREATE TABLE IF NOT EXISTS daily(
                user_id INTEGER NOT NULL,
                day TEXT NOT NULL,
                key TEXT NOT NULL,
                n INTEGER NOT NULL,
                PRIMARY KEY(user_id, day, key)
            );
            CREATE TABLE IF NOT EXISTS arena(
                user_id INTEGER PRIMARY KEY,
                item_id TEXT NOT NULL,
                created INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trades(
                id TEXT PRIMARY KEY,
                from_id INTEGER NOT NULL,
                from_item TEXT NOT NULL,
                to_id INTEGER,
                to_item TEXT
            );
            """
        )
        have = {r["name"] for r in self.c.execute("PRAGMA table_info(users)")}
        with self.c:
            for name, spec in NEW_COLUMNS.items():
                if name not in have:
                    self.c.execute(f"ALTER TABLE users ADD COLUMN {name} {spec}")
            self.c.execute("DELETE FROM daily WHERE day<?", (today().isoformat(),))

    def close(self):
        self.c.close()

    def touch(self, uid: int, name: str) -> bool:
        """Створює гравця або оновлює його ім'я. True, якщо гравець новий."""
        with self.c:
            new = self.c.execute(
                "INSERT OR IGNORE INTO users(id, name, balance, created) VALUES(?,?,?,?)",
                (uid, name, game.START_BALANCE, int(time.time())),
            ).rowcount
            if not new:
                self.c.execute(
                    "UPDATE users SET name=?, blocked=0 WHERE id=? AND (name<>? OR blocked)",
                    (name, uid, name),
                )
        return bool(new)

    def user(self, uid: int) -> sqlite3.Row:
        return self.c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

    def inventory(self, uid: int) -> list[tuple[game.Item, int]]:
        """Предмети гравця, найцінніші першими."""
        rows = self.c.execute("SELECT item_id, qty FROM inventory WHERE user_id=?", (uid,))
        inv = [(game.ITEMS[r["item_id"]], r["qty"]) for r in rows if r["item_id"] in game.ITEMS]
        return sorted(inv, key=lambda x: (-x[0].price, x[0].name))

    def qty(self, uid: int, item_id: str) -> int:
        r = self.c.execute(
            "SELECT qty FROM inventory WHERE user_id=? AND item_id=?", (uid, item_id)
        ).fetchone()
        return r["qty"] if r else 0

    def open_case(self, uid: int, case: game.Case) -> tuple[game.Item, bool]:
        """Списує монети й видає предмет однією транзакцією. -> (предмет, чи новий)"""
        item = game.roll(case)
        with self.c:
            cur = self.c.execute(
                "UPDATE users SET balance=balance-?, xp=xp+?, opened=opened+1 "
                "WHERE id=? AND balance>=?",
                (case.price, case.xp, uid, case.price),
            )
            if not cur.rowcount:
                raise NotEnoughCoins
            is_new = self.qty(uid, item.id) == 0
            self._add_item(uid, item.id)
            self._bump(uid, "opened")
        return item, is_new

    # Методи з підкресленням викликаються всередині чужої транзакції.

    def _add_item(self, uid: int, item_id: str) -> None:
        self.c.execute(
            "INSERT INTO inventory VALUES(?,?,1) "
            "ON CONFLICT(user_id, item_id) DO UPDATE SET qty=qty+1",
            (uid, item_id),
        )

    def _take_item(self, uid: int, item_id: str, n: int = 1) -> None:
        if n == self.qty(uid, item_id):
            self.c.execute("DELETE FROM inventory WHERE user_id=? AND item_id=?", (uid, item_id))
        else:
            self.c.execute(
                "UPDATE inventory SET qty=qty-? WHERE user_id=? AND item_id=?", (n, uid, item_id)
            )

    def _pay(self, uid: int, amount: int) -> None:
        self.c.execute("UPDATE users SET balance=balance+? WHERE id=?", (amount, uid))

    def _bump(self, uid: int, key: str, n: int = 1) -> None:
        self.c.execute(
            "INSERT INTO daily VALUES(?,?,?,?) "
            "ON CONFLICT(user_id, day, key) DO UPDATE SET n=n+excluded.n",
            (uid, today().isoformat(), key, n),
        )

    def _remove(self, uid: int, item: game.Item, n: int) -> int:
        self._take_item(uid, item.id, n)
        self._pay(uid, n * item.price)
        self._bump(uid, "sold", n)
        return n * item.price

    def sell_one(self, uid: int, item: game.Item) -> int:
        """Повертає виручку (0, якщо предмета вже немає)."""
        with self.c:
            return self._remove(uid, item, 1) if self.qty(uid, item.id) else 0

    def sell_duplicates(self, uid: int) -> tuple[int, int]:
        """Продає все, крім одного екземпляра кожного. -> (кількість, виручка)"""
        count = total = 0
        with self.c:
            for item, qty in self.inventory(uid):
                if qty > 1:
                    total += self._remove(uid, item, qty - 1)
                    count += qty - 1
        return count, total

    def claim_bonus(self, uid: int, now: int | None = None) -> int:
        """0 — бонус видано, інакше скільки секунд ще чекати."""
        now = int(time.time()) if now is None else now
        with self.c:
            cur = self.c.execute(
                "UPDATE users SET balance=balance+?, last_bonus=? WHERE id=? AND last_bonus<=?",
                (game.BONUS_AMOUNT, now, uid, now - game.BONUS_COOLDOWN),
            )
        if cur.rowcount:
            return 0
        return self.user(uid)["last_bonus"] + game.BONUS_COOLDOWN - now

    def ranking(self, kind: str) -> list[tuple[int, str, int]]:
        """Усі гравці за спаданням: (id, ім'я, значення). kind: wealth | opened | wins"""
        users = self.c.execute("SELECT id, name, balance, opened, wins FROM users").fetchall()
        if kind in ("opened", "wins"):
            score = {u["id"]: u[kind] for u in users}
        else:
            score = {u["id"]: u["balance"] for u in users}
            for r in self.c.execute("SELECT * FROM inventory"):
                if r["item_id"] in game.ITEMS:
                    score[r["user_id"]] += game.ITEMS[r["item_id"]].price * r["qty"]
        rows = [(u["id"], u["name"], score[u["id"]]) for u in users]
        return sorted(rows, key=lambda x: (-x[2], x[0]))

    # ---------- щоденне ----------

    def daily(self, uid: int) -> dict[str, int]:
        """Лічильники гравця за сьогодні (за Києвом)."""
        return {r["key"]: r["n"] for r in self.c.execute(
            "SELECT key, n FROM daily WHERE user_id=? AND day=?", (uid, today().isoformat()))}

    def gift(self, uid: int) -> tuple[bool, int]:
        """(чи доступний подарунок, день серії, за який він буде або вже отриманий)"""
        u, day = self.user(uid), today()
        if u["last_daily"] == day.isoformat():
            return False, u["streak"]
        kept = u["last_daily"] == (day - timedelta(days=1)).isoformat()
        return True, u["streak"] + 1 if kept else 1

    def claim_gift(self, uid: int) -> int:
        """Видає щоденний подарунок. 0, якщо сьогодні вже отримано."""
        available, streak = self.gift(uid)
        if not available:
            return 0
        amount = game.DAILY_STEP * min(streak, game.DAILY_MAX)
        with self.c:
            self.c.execute("UPDATE users SET balance=balance+?, streak=?, last_daily=? WHERE id=?",
                           (amount, streak, today().isoformat(), uid))
        return amount

    def claim_quest(self, uid: int, key: str) -> int:
        """Видає нагороду за завдання. 0, якщо не виконано або вже отримано."""
        _, goal, reward = game.QUESTS[key]
        d = self.daily(uid)
        if d.get(key, 0) < goal or f"claim:{key}" in d:
            return 0
        with self.c:
            self._bump(uid, f"claim:{key}")
            self._pay(uid, reward)
        return reward

    # ---------- бої ----------

    def _record_fight(self, uid: int, won: bool) -> None:
        self.c.execute("UPDATE users SET fights=fights+1, wins=wins+?, xp=xp+? WHERE id=?",
                       (int(won), game.FIGHT_XP, uid))
        if won:
            self._bump(uid, "won")

    def fight_bot(self, uid: int, item: game.Item) -> tuple[game.Item, game.Fight, int] | None:
        """(суперник, бій, нагорода) або None, якщо бої на сьогодні закінчились."""
        if self.daily(uid).get("fights", 0) >= game.FIGHTS_PER_DAY:
            return None
        enemy = game.bot_enemy(item)
        result = game.fight(item, enemy)
        reward = game.win_reward(enemy) if result.won else 0
        with self.c:
            self._bump(uid, "fights")
            self._record_fight(uid, result.won)
            self._pay(uid, reward)
        return enemy, result, reward

    def in_arena(self, uid: int) -> game.Item | None:
        r = self.c.execute("SELECT item_id FROM arena WHERE user_id=?", (uid,)).fetchone()
        return game.ITEMS[r["item_id"]] if r else None

    def leave_arena(self, uid: int) -> bool:
        """Знімає заявку й повертає ставку."""
        with self.c:
            left = self.c.execute("DELETE FROM arena WHERE user_id=?", (uid,)).rowcount
            if left:
                self._pay(uid, game.PVP_STAKE)
        return bool(left)

    def join_arena(self, uid: int, item: game.Item) -> tuple[int, game.Item, game.Fight] | None:
        """Шукає суперника. -> (id суперника, його персонаж, бій) або None: заявка чекає."""
        if self.in_arena(uid):
            return None
        waiting = self.c.execute("SELECT * FROM arena ORDER BY created, rowid").fetchall()
        with self.c:
            if not self.c.execute("UPDATE users SET balance=balance-? WHERE id=? AND balance>=?",
                                  (game.PVP_STAKE, uid, game.PVP_STAKE)).rowcount:
                raise NotEnoughCoins
            for r in waiting:
                foe, foe_item = r["user_id"], game.ITEMS[r["item_id"]]
                if not self.qty(foe, foe_item.id):  # персонажа вже продано чи обміняно
                    self.c.execute("DELETE FROM arena WHERE user_id=?", (foe,))
                    self._pay(foe, game.PVP_STAKE)
                    continue
                if not 0.6 <= foe_item.power / item.power <= 1 / 0.6:
                    continue  # надто різна сила
                result = game.fight(item, foe_item)
                self.c.execute("DELETE FROM arena WHERE user_id=?", (foe,))
                self._pay(uid if result.won else foe, 2 * game.PVP_STAKE)
                self._record_fight(uid, result.won)
                self._record_fight(foe, not result.won)
                return foe, foe_item, result
            self.c.execute("INSERT INTO arena VALUES(?,?,?)", (uid, item.id, int(time.time())))
        return None

    # ---------- друзі ----------

    def invite(self, uid: int, inviter: int) -> bool:
        """Прив'язує новачка до того, хто запросив, і дає новачку бонус."""
        if uid == inviter or not self.user(inviter):
            return False
        with self.c:
            done = self.c.execute(
                "UPDATE users SET invited_by=?, balance=balance+? WHERE id=? AND invited_by IS NULL",
                (inviter, game.REFERRAL_BONUS, uid),
            ).rowcount
        return bool(done)

    def pay_inviter(self, uid: int) -> int | None:
        """Після першого кейса новачка платить тому, хто запросив. -> його id"""
        with self.c:
            r = self.c.execute(
                "UPDATE users SET invite_paid=1 WHERE id=? AND invite_paid=0 "
                "AND invited_by IS NOT NULL AND opened>0 RETURNING invited_by", (uid,)
            ).fetchone()
            if not r:
                return None
            self._pay(r["invited_by"], game.REFERRAL_BONUS)
        return r["invited_by"]

    def friends(self, uid: int) -> tuple[int, int]:
        """(запрошено, з них відкрили кейс)"""
        r = self.c.execute("SELECT COUNT(*) a, COALESCE(SUM(invite_paid),0) b "
                           "FROM users WHERE invited_by=?", (uid,)).fetchone()
        return r["a"], r["b"]

    # ---------- обмін ----------

    def trade(self, tid: str) -> sqlite3.Row | None:
        return self.c.execute("SELECT * FROM trades WHERE id=?", (tid,)).fetchone()

    def trades_of(self, uid: int) -> list[sqlite3.Row]:
        return self.c.execute("SELECT * FROM trades WHERE from_id=? ORDER BY rowid", (uid,)).fetchall()

    def new_trade(self, uid: int, item: game.Item) -> str | None:
        """Створює пропозицію. None, якщо предмета немає або пропозицій забагато."""
        if not self.qty(uid, item.id) or len(self.trades_of(uid)) >= game.MAX_TRADES:
            return None
        tid = secrets.token_hex(6)
        with self.c:
            self.c.execute("INSERT INTO trades(id, from_id, from_item) VALUES(?,?,?)",
                           (tid, uid, item.id))
        return tid

    def offer_trade(self, tid: str, uid: int, item: game.Item) -> bool:
        """Другий гравець пропонує свій предмет навзаєм."""
        if not self.qty(uid, item.id):
            return False
        with self.c:
            return bool(self.c.execute(
                "UPDATE trades SET to_id=?, to_item=? WHERE id=? AND to_id IS NULL AND from_id<>?",
                (uid, item.id, tid, uid)).rowcount)

    def reject_offer(self, tid: str, uid: int) -> None:
        with self.c:
            self.c.execute("UPDATE trades SET to_id=NULL, to_item=NULL WHERE id=? AND from_id=?",
                           (tid, uid))

    def cancel_trade(self, tid: str, uid: int) -> None:
        with self.c:
            self.c.execute("DELETE FROM trades WHERE id=? AND from_id=?", (tid, uid))

    def accept_trade(self, tid: str, uid: int, other: int, other_item: str) -> bool:
        """Міняє предмети місцями. False, якщо пропозиція змінилась або предмета вже немає."""
        t = self.trade(tid)
        if (not t or t["from_id"] != uid or t["to_id"] != other or t["to_item"] != other_item
                or not self.qty(uid, t["from_item"]) or not self.qty(other, other_item)):
            return False
        with self.c:
            self._take_item(uid, t["from_item"])
            self._take_item(other, other_item)
            self._add_item(uid, other_item)
            self._add_item(other, t["from_item"])
            self.c.execute("DELETE FROM trades WHERE id=?", (tid,))
        return True

    # ---------- адмінка ----------

    def stats(self) -> dict[str, int]:
        day_ago = int(time.time()) - 86400
        r = self.c.execute(
            "SELECT COUNT(*) users, COALESCE(SUM(created>?),0) new, COALESCE(SUM(blocked),0) blocked, "
            "COALESCE(SUM(balance),0) coins, COALESCE(SUM(opened),0) opened, "
            "COALESCE(SUM(fights),0) fights FROM users", (day_ago,)).fetchone()
        active = self.c.execute("SELECT COUNT(DISTINCT user_id) FROM daily WHERE day=?",
                                (today().isoformat(),)).fetchone()[0]
        return {**dict(r), "active": active}

    def give(self, uid: int, amount: int) -> bool:
        """Додає монети (від'ємна кількість забирає, але не нижче нуля)."""
        with self.c:
            return bool(self.c.execute("UPDATE users SET balance=MAX(0, balance+?) WHERE id=?",
                                       (amount, uid)).rowcount)

    def recipients(self) -> list[int]:
        return [r["id"] for r in self.c.execute("SELECT id FROM users WHERE blocked=0")]

    def set_blocked(self, uid: int) -> None:
        with self.c:
            self.c.execute("UPDATE users SET blocked=1 WHERE id=?", (uid,))
