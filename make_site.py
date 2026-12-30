"""Збирає сайт у _site/ з site/index.html, картинок і даних гри. Потрібен pillow."""
import json
import shutil
from pathlib import Path

from PIL import Image

import game

ROOT = Path(__file__).parent
OUT = ROOT / "_site"

shutil.rmtree(OUT, ignore_errors=True)
(OUT / "img").mkdir(parents=True)
shutil.copy(ROOT / "site/index.html", OUT)
shutil.copy(ROOT / "assets/menu.jpg", OUT / "img")
(OUT / ".nojekyll").touch()
for name in (*game.ITEMS, "battle", "trade", "daily", "top"):
    Image.open(ROOT / f"assets/{name}.jpg").resize((640, 360), Image.LANCZOS).save(
        OUT / f"img/{name}.webp", quality=82)
data = {
    "items": [{k: getattr(i, k) for k in ("id", "name", "rarity", "price", "power")}
              for i in game.ITEMS.values()],
    "cases": [{"name": c.name, "emoji": c.emoji, "chances": c.chances} for c in game.CASES.values()],
    "rarities": {k: v[1].capitalize() for k, v in game.RARITIES.items()},
}
(OUT / "data.js").write_text("const GAME = " + json.dumps(data, ensure_ascii=False) + ";\n")
