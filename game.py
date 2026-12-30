"""Ігрові дані та баланс: персонажі, рідкості, кейси. Все налаштовується тут."""
import random
from dataclasses import dataclass

START_BALANCE = 500
BONUS_AMOUNT = 300
BONUS_COOLDOWN = 4 * 3600  # секунди
XP_PER_LEVEL = 100

# бої
FIGHTS_PER_DAY = 10  # боїв із ботом на день
FIGHT_XP = 15
PVP_STAKE = 100  # ставка кожного гравця, переможець забирає обидві

# щоденне
DAILY_STEP = 100  # подарунок = DAILY_STEP * день серії
DAILY_MAX = 7
QUESTS = {  # ключ: (опис, скільки треба, нагорода)
    "opened": ("🎁 Відкрий кейси", 3, 150),
    "won": ("⚔️ Виграй бої", 3, 200),
    "sold": ("💸 Продай предмети", 5, 100),
}

REFERRAL_BONUS = 300  # новачку одразу, тому, хто запросив, — після першого кейса новачка
MAX_TRADES = 5  # активних пропозицій обміну на гравця

# рідкість: (значок, назва)
RARITIES = {
    "common": ("⚪", "Звичайний"),
    "rare": ("🔵", "Рідкісний"),
    "epic": ("🟣", "Епічний"),
    "legendary": ("🟡", "Легендарний"),
    "secret": ("🔴", "СЕКРЕТНИЙ"),
}


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    emoji: str
    rarity: str
    price: int  # ціна продажу
    power: int  # сила в бою

    @property
    def hp(self) -> int:
        return self.power * 5

    @property
    def icon(self) -> str:
        return RARITIES[self.rarity][0]

    @property
    def rarity_name(self) -> str:
        return RARITIES[self.rarity][1]


@dataclass(frozen=True)
class Case:
    id: str
    name: str
    emoji: str
    price: int
    xp: int
    chances: dict[str, float]  # рідкість -> відсоток, у сумі 100


# id зберігаються в базі: назву й ціну міняти можна, id — ні.
ITEMS = {
    i.id: i
    for i in (
        Item("lirili", "Lirilì Larilà", "🐘🌵", "common", 20, 10),
        Item("trippi", "Trippi Troppi", "🐱🐟", "common", 25, 11),
        Item("boneca", "Boneca Ambalabu", "🐸🛞", "common", 30, 12),
        Item("talpa", "Talpa Di Fero", "🐾⚙️", "common", 30, 13),
        Item("svinina", "Svinina Bombardino", "🐷💣", "common", 35, 14),
        Item("pipikiwi", "Pipi Kiwi", "🐤🥝", "common", 40, 15),
        Item("noobini", "Noobini Pizzanini", "👶🍕", "common", 20, 10),
        Item("timcheese", "Tim Cheese", "🐭🧀", "common", 20, 10),
        Item("pipicorni", "Pipi Corni", "🐤🌽", "common", 25, 11),
        Item("fluriflura", "Fluriflura", "🌸🐝", "common", 25, 11),
        Item("titisahur", "Ti Ti Ti Sahur", "🪵🔔", "common", 30, 12),
        Item("raccooni", "Raccooni Jandelini", "🦝🕯️", "common", 30, 12),
        Item("pipiavocado", "Pipi Avocado", "🐤🥑", "common", 30, 13),
        Item("tartaragno", "Tartaragno", "🐢🕷️", "common", 30, 13),
        Item("cocosino", "Penguino Cocosino", "🐧🥥", "common", 35, 14),
        Item("footera", "Gangster Footera", "🦶🎩", "common", 35, 14),
        Item("cacto", "Cacto Hipopotamo", "🦛🌵", "common", 40, 15),
        Item("bobritto", "Bandito Bobritto", "🦫💰", "common", 40, 15),
        Item("patapim", "Brr Brr Patapim", "🐒🌳", "rare", 80, 20),
        Item("trulimero", "Trulimero Trulicina", "🐟🦵", "rare", 90, 21),
        Item("bananita", "Bananita Dolphinita", "🍌🐬", "rare", 100, 22),
        Item("burbaloni", "Burbaloni Luliloli", "🥥🦫", "rare", 110, 23),
        Item("assassino", "Cappuccino Assassino", "☕🥷", "rare", 120, 25),
        Item("avocadini", "Avocadini Guffo", "🦉🥑", "rare", 80, 20),
        Item("salamino", "Salamino Penguino", "🐧🍖", "rare", 85, 20),
        Item("bambini", "Bambini Crostini", "👶🥐", "rare", 90, 21),
        Item("perochello", "Perochello Lemonchello", "🐶🍋", "rare", 95, 21),
        Item("tatasahur", "Ta Ta Ta Ta Sahur", "👻🥁", "rare", 100, 22),
        Item("quivioli", "Quivioli Ameleonni", "🦎🎨", "rare", 100, 22),
        Item("pandaccini", "Pandaccini Bananini", "🐼🍌", "rare", 105, 23),
        Item("flamingelli", "Strawberrelli Flamingelli", "🦩🍓", "rare", 110, 24),
        Item("bicus", "Brri Brri Bicus Dicus", "🐦🏛️", "rare", 115, 24),
        Item("cocofanto", "Elefanto Cocofanto", "🐘🥥", "rare", 120, 25),
        Item("chimpanzini", "Chimpanzini Bananini", "🐵🍌", "epic", 300, 32),
        Item("frigo", "Frigo Camelo", "🐪🧊", "epic", 330, 34),
        Item("glorbo", "Glorbo Fruttodrillo", "🐊🍉", "epic", 370, 36),
        Item("ballerina", "Ballerina Cappuccina", "🩰☕", "epic", 400, 38),
        Item("spioniro", "Spioniro Golubiro", "🕊️🕵️", "epic", 300, 32),
        Item("zibra", "Zibra Zubra Zibralini", "🦓🍉", "epic", 320, 33),
        Item("toasterino", "Rhino Toasterino", "🦏🍞", "epic", 335, 34),
        Item("orangutini", "Orangutini Ananassini", "🦧🍍", "epic", 350, 35),
        Item("octopusini", "Blueberrinni Octopusini", "🐙🫐", "epic", 350, 35),
        Item("tigrilini", "Tigrilini Watermelini", "🐯🍉", "epic", 365, 36),
        Item("cavallo", "Cavallo Virtuoso", "🐎🎻", "epic", 380, 37),
        Item("gorillo", "Gorillo Watermelondrillo", "🦍🍉", "epic", 400, 38),
        Item("bombombini", "Bombombini Gusini", "🪿💥", "legendary", 1000, 48),
        Item("tungtung", "Tung Tung Tung Sahur", "🪵🥁", "legendary", 1250, 52),
        Item("bombardiro", "Bombardiro Crocodilo", "🐊✈️", "legendary", 1500, 56),
        Item("signora", "Espressona Signora", "☕👠", "legendary", 1000, 48),
        Item("girafa", "Girafa Celestre", "🦒🌌", "legendary", 1100, 49),
        Item("trenostruzzo", "Trenostruzzo Turbo 3000", "🚂🦤", "legendary", 1200, 51),
        Item("odin", "Odin Din Din Dun", "🍊💪", "legendary", 1300, 53),
        Item("statutino", "Statutino Libertino", "🗽🦅", "legendary", 1400, 54),
        Item("matteo", "Matteo", "🌳🎩", "legendary", 1500, 56),
        Item("tralalero", "Tralalero Tralala", "🦈👟", "secret", 6000, 75),
        Item("vacca", "La Vacca Saturno Saturnita", "🐄🪐", "secret", 9000, 85),
        Item("medussi", "Graipuss Medussi", "🍇🪼", "secret", 6000, 75),
        Item("tralaleritos", "Los Tralaleritos", "🦈👶", "secret", 7000, 78),
        Item("nuclearo", "Nuclearo Dinossauro", "🦖☢️", "secret", 8000, 82),
        Item("garama", "Garama e Madundung", "🥫👑", "secret", 9000, 85),
    )
}

CASES = {
    c.id: c
    for c in (
        Case("basic", "Базовий кейс", "📦", 100, 10,
             {"common": 72, "rare": 22, "epic": 5, "legendary": 0.9, "secret": 0.1}),
        Case("premium", "Преміум кейс", "🎁", 500, 40,
             {"common": 10, "rare": 40, "epic": 38, "legendary": 11, "secret": 1}),
        Case("mythic", "Міфічний кейс", "💎", 2000, 150,
             {"epic": 40, "legendary": 49, "secret": 11}),
    )
}

_rng = random.SystemRandom()


def items_of(rarity: str) -> list[Item]:
    return [i for i in ITEMS.values() if i.rarity == rarity]


def roll(case: Case) -> Item:
    rarity = _rng.choices(list(case.chances), list(case.chances.values()))[0]
    return _rng.choice(items_of(rarity))


def level(xp: int) -> tuple[int, int]:
    """(рівень, досвід у межах рівня)"""
    return xp // XP_PER_LEVEL + 1, xp % XP_PER_LEVEL


@dataclass(frozen=True)
class Fight:
    won: bool  # чи переміг перший боєць
    rounds: list[tuple[int, int, str]]  # (HP першого, HP другого, опис удару)


def bot_enemy(item: Item) -> Item:
    """Суперник-бот схожої сили."""
    ranked = sorted(ITEMS.values(), key=lambda i: abs(i.power - item.power))
    return _rng.choice(ranked[:5])


def fight(a: Item, b: Item) -> Fight:
    hp = [a.hp, b.hp]
    who = _rng.randrange(2)
    rounds = []
    while min(hp) > 0:
        attacker = (a, b)[who]
        crit = _rng.random() < 0.15
        damage = max(1, round(attacker.power * _rng.uniform(0.7, 1.3) * (2 if crit else 1)))
        hp[1 - who] = max(0, hp[1 - who] - damage)
        rounds.append((hp[0], hp[1],
                       f"{attacker.emoji} б'є на {damage}" + (" 💥 КРИТ!" if crit else "")))
        who = 1 - who
    return Fight(hp[0] > 0, rounds)


def win_reward(enemy: Item) -> int:
    return 10 + enemy.power
