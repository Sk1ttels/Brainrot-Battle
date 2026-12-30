"""Малює картинки в assets/. Боту не потрібен: лише якщо хочеш перемалювати стандартні.

pip install pillow; потрібен шрифт Noto Color Emoji.
Щоб поставити власну картинку, просто заміни файл assets/<id>.jpg (бажано 960x540).
"""
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import game

W, H = 960, 540
OUT = Path(__file__).parent / "assets"
EMOJI = ImageFont.truetype("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109)
FONT = "/usr/share/fonts/truetype/ubuntu/Ubuntu[wdth,wght].ttf"
COLORS = {
    "common": ((92, 104, 122), (30, 34, 44)), "rare": ((38, 120, 235), (10, 22, 62)),
    "epic": ((160, 62, 235), (34, 10, 62)), "legendary": ((250, 176, 32), (92, 34, 4)),
    "secret": ((240, 40, 72), (52, 0, 20)),
}


def font(size):
    f = ImageFont.truetype(FONT, size)
    f.set_variation_by_axes([100, 800])
    return f


def emoji(char, size):
    im = Image.new("RGBA", (180, 180))
    ImageDraw.Draw(im).text((90, 90), char, font=EMOJI, embedded_color=True, anchor="mm")
    im = im.crop(im.getbbox())
    k = size / max(im.size)
    return im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)


def split(chars):
    """Розбиває рядок на окремі емодзі (FE0F лишається з попереднім)."""
    out = []
    for ch in chars:
        if ch == "\ufe0f":
            out[-1] += ch
        else:
            out.append(ch)
    return out


def background(light, dark, seed):
    rng = random.Random(seed)
    glow = Image.radial_gradient("L").resize((W * 3 // 2, W * 3 // 2))
    left, top = (glow.width - W) // 2, (glow.height - H) // 2 - 20
    glow = glow.crop((left, top, left + W, top + H))
    im = Image.composite(Image.new("RGB", (W, H), dark), Image.new("RGB", (W, H), light), glow)
    rays = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(rays)
    for a in range(0, 360, 24):
        d.pieslice((-W, H // 2 - 20 - 2 * W, 2 * W, H // 2 - 20 + 2 * W), a, a + 10, fill=(255, 255, 255, 20))
    for _ in range(45):
        x, y, r = rng.randrange(W), rng.randrange(H), rng.choice((2, 3, 4, 6))
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, rng.randrange(40, 130)))
    im = im.convert("RGBA")
    im.alpha_composite(rays)
    return im


def paste(im, pic, cx, cy):
    pos = (cx - pic.width // 2, cy - pic.height // 2)
    shadow = Image.new("RGBA", (W, H))
    shadow.paste((0, 0, 0, 150), (pos[0], pos[1] + 14), pic.getchannel("A"))
    im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12)))
    im.alpha_composite(pic, pos)


def title(im, text, y, size, fill="white"):
    f = font(size)
    while f.getlength(text) > W - 100:
        size -= 2
        f = font(size)
    ImageDraw.Draw(im).text((W // 2, y), text, font=f, fill=fill, anchor="mm",
                            stroke_width=max(2, size // 14), stroke_fill=(0, 0, 0))


def save(im, name, light):
    ImageDraw.Draw(im).rounded_rectangle((10, 10, W - 11, H - 11), 28, outline=light, width=6)
    im.convert("RGB").save(OUT / f"{name}.jpg", quality=90)


def character(item):
    light, dark = COLORS[item.rarity]
    im = background(light, dark, item.id)
    main, second = split(item.emoji)
    paste(im, emoji(main, 270), W // 2 - 50, 210)
    paste(im, emoji(second, 150), W // 2 + 135, 270)
    title(im, item.name, 418, 60)
    title(im, f"{item.rarity_name.upper()}  •  СИЛА {item.power}", 482, 34)
    save(im, item.id, light)


def banner(name, text, icons, light, dark):
    im = background(light, dark, name)
    if len(icons) == 1:
        paste(im, emoji(icons[0], 280), W // 2, 215)
    else:
        for i, icon in enumerate(icons):
            mid = i == len(icons) // 2
            paste(im, emoji(icon, 230 if mid else 170), W // 2 + (i - len(icons) // 2) * 250, 205 if mid else 235)
    title(im, text, 435, 84)
    save(im, name, light)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for it in game.ITEMS.values():
        character(it)
    purple, blue = ((150, 60, 240), (22, 8, 52)), ((30, 130, 240), (6, 18, 56))
    gold, red, green = ((250, 180, 40), (80, 30, 4)), ((240, 60, 60), (50, 4, 16)), ((40, 190, 110), (4, 44, 30))
    banner("menu", "BRAINROT BATTLE", ["🦈", "🧠", "🐊"], *purple)
    banner("cases", "КЕЙСИ", ["📦", "🎁", "💎"], *purple)
    banner("case_basic", "БАЗОВИЙ КЕЙС", ["📦"], *blue)
    banner("case_premium", "ПРЕМІУМ КЕЙС", ["🎁"], *purple)
    banner("case_mythic", "МІФІЧНИЙ КЕЙС", ["💎"], *red)
    banner("inventory", "ІНВЕНТАР", ["🎒"], *green)
    banner("profile", "ПРОФІЛЬ", ["👤"], *purple)
    banner("balance", "БАЛАНС", ["💰"], *gold)
    banner("top", "ТОП ГРАВЦІВ", ["🥈", "🏆", "🥉"], *gold)
    banner("battle", "АРЕНА", ["🐊", "⚔", "🦈"], *red)
    banner("daily", "ЩОДЕННЕ", ["📅"], *green)
    banner("friends", "ДРУЗІ", ["👥"], *purple)
    banner("trade", "ОБМІН", ["🔄"], *green)
