# Bingo Board Images
# Josh White
# Last Edited: 12/30/2026
# Purpose: Draws the bingo board images that get posted in Discord.
# Notes: Put board_bg.png and logo.png in assets/ to change the look. .jpg works too, and without them it's a
#   plain dark board.

import io
import os
import textwrap

from PIL import Image, ImageDraw, ImageFont, ImageOps

from services import bingo_db as db
from services.xp import short

CELL, GAP, PAD = 200, 10, 18
BG, CELL_BG, TEXT, SUB, LINE = (24, 26, 32), (44, 47, 56), (240, 240, 240), (175, 180, 192), (70, 74, 86)

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
MAX_BYTES = 9_000_000   # Discord's upload limit is 10 MB

# Team colors, assigned in order unless an admin picks one
PALETTE = {
    "red": (231, 76, 60), "blue": (52, 152, 219), "green": (46, 204, 113), "purple": (155, 89, 182),
    "orange": (230, 126, 34), "teal": (26, 188, 156), "pink": (233, 30, 99), "yellow": (241, 196, 15),
    "white": (236, 240, 241), "brown": (160, 110, 70),
}
ORDER = list(PALETTE)


# Function: rgb
# Purpose: The purpose of this function is to get the RGB color for a team.
# Inputs: name, idx
# Outputs: The color as (red, green, blue)
def rgb(name: str | None, idx: int = 0) -> tuple[int, int, int]:
    return PALETTE.get((name or "").lower(), PALETTE[ORDER[idx % len(ORDER)]])


# Function: _font
# Purpose: The purpose of this function is to load the font at a size.
# Inputs: size
# Outputs: The font
def _font(size: int):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)   # Pillow 10.1+
    except TypeError:
        return ImageFont.load_default()


# Function: _dim
# Purpose: The purpose of this function is to darken a color by mixing it with the tile color.
# Inputs: c, f
# Outputs: The color as (red, green, blue)
def _dim(c, f=0.35):
    return tuple(int(v * f + CELL_BG[i] * (1 - f)) for i, v in enumerate(c))


# Function: _ink
# Purpose: The purpose of this function is to pick black or white text, whichever reads better on a color.
# Inputs: c
# Outputs: The color as (red, green, blue)
def _ink(c):   # black or white text, whichever reads better on c
    return (20, 20, 20) if (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) > 150 else (255, 255, 255)


# Function: all_lines
# Purpose: The purpose of this function is to list every row and column on the board.
# Inputs: n (how many tiles are on the board)
# Outputs: Dictionary of name, like "row 2", to the tile numbers in it
def all_lines(n: int) -> dict[str, range]:
    cols, rows = db.grid(n)
    if cols < 2 or rows < 2:
        return {}
    lines = {f"row {r + 1}": range(r * cols + 1, (r + 1) * cols + 1) for r in range(rows)}
    lines |= {f"column {chr(65 + c) if c < 26 else c + 1}": range(c + 1, rows * cols + 1, cols) for c in range(cols)}
    return lines


# Function: full_lines
# Purpose: The purpose of this function is to find the rows and columns a team has finished. A row or column with an
#   empty spot at the end of the board doesn't count.
# Inputs: done (the numbers of their finished tiles), n (how many tiles are on the board)
# Outputs: Set of names, like "row 2" and "column E"
def full_lines(done: set[int], n: int) -> set[str]:
    return {name for name, spots in all_lines(n).items() if all(p in done for p in spots)}


# Function: _asset
# Purpose: The purpose of this function is to load an image from the assets folder.
# Inputs: name
# Outputs: The image, or None if it's not there
def _asset(name: str) -> Image.Image | None:
    for ext in ("png", "jpg", "jpeg"):
        path = os.path.join(ASSETS, f"{name}.{ext}")
        if os.path.exists(path):
            return Image.open(path)
    return None


# Function: _canvas
# Purpose: The purpose of this function is to make a blank board with the background, logo, title and subtitle
#   on it.
# Inputs: w, h, head, title, subtitle, title_size
# Outputs: The image and the tool to draw on it
def _canvas(w: int, h: int, head: int, title: str, subtitle: str, title_size: int):
    bg = _asset("board_bg")
    if bg:
        img = ImageOps.fit(bg.convert("RGB"), (w, h), Image.Resampling.LANCZOS)
        panel = (PAD // 2, PAD // 2, w - PAD // 2, head - PAD // 2)   # darker strip so the header stays readable
        img.paste(Image.blend(img.crop(panel), Image.new("RGB", (panel[2] - panel[0], panel[3] - panel[1]), BG), 0.72),
                  panel[:2])
    else:
        img = Image.new("RGB", (w, h), BG)

    room = w - PAD * 2
    logo = _asset("logo")
    if logo:
        size = min(head - PAD * 2, 220)
        logo = ImageOps.contain(logo.convert("RGBA"), (size * 2, size), Image.Resampling.LANCZOS)
        img.paste(logo, (w - PAD - logo.width, (head - logo.height) // 2), logo)
        room -= logo.width + PAD

    d = ImageDraw.Draw(img)
    f_title = _font(title_size)
    while title_size > 14 and d.textlength(title, font=f_title) > room:   # long names shrink to fit
        title_size -= 1
        f_title = _font(title_size)
    d.text((PAD, PAD), title, font=f_title, fill=TEXT)
    d.text((PAD, PAD + 38), subtitle, font=_font(17), fill=SUB)
    return img, d


# Function: _save
# Purpose: The purpose of this function is to save the board as a JPEG that fits under Discord's upload limit.
# Inputs: img
# Outputs: The image data
def _save(img: Image.Image) -> io.BytesIO:
    for quality in (92, 85, 75, 60):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality, subsampling=0)
        if buf.tell() <= MAX_BYTES:
            break
    buf.seek(0)
    return buf


# Function: _tile_text
# Purpose: The purpose of this function is to write the number, points and name on a tile.
# Inputs: d, x, y, t, n (how many tiles are on the board), f_small, f_tile, top
# Outputs: None
def _tile_text(d, x, y, t, n, f_small, f_tile, top=8):
    d.text((x + 10, y + top), db.label(t, n), font=f_small, fill=SUB)
    d.text((x + CELL - 10, y + top), f"{t['points']} pt", font=f_small, fill=SUB, anchor="ra")
    ty = y + 38
    for line in textwrap.wrap(t["name"], width=17)[:4]:
        d.text((x + CELL / 2, ty), line, font=f_tile, fill=TEXT, anchor="ma")
        ty += 22


# Function: render_shared
# Purpose: The purpose of this function is to draw the board everybody sees. Each tile has a chip per team that
#   shows if they finished it, started it or haven't. With lockout on, a finished tile is shaded in the winner's
#   color.
# Inputs: title, subtitle, tiles, teams, lockout
# Outputs: The image data
def render_shared(title: str, subtitle: str, tiles: list, teams: list[dict], lockout: bool = False) -> io.BytesIO:
    cols, rows = db.grid(len(tiles))
    f_sub, f_tile, f_small, f_chip = _font(17), _font(17), _font(15), _font(14)

    # legend: one line per team
    legend_h = 30 * len(teams)
    head = 70 + legend_h + 24
    w = max(PAD * 2 + cols * CELL + (cols - 1) * GAP, 520)
    h = head + rows * CELL + (rows - 1) * GAP + PAD
    img, d = _canvas(w, h, head, title, subtitle, 30)
    ly = 70 + PAD - 4
    for rank, tm in enumerate(teams, start=1):
        d.rounded_rectangle((PAD, ly, PAD + 22, ly + 22), radius=5, fill=tm["color"])
        d.text((PAD + 32, ly + 2), f"{rank}. {tm['name']}  ·  {tm['points']} pts  ·  {tm['done']}/{len(tiles)} tiles",
               font=f_sub, fill=TEXT)
        ly += 30

    chip_h = 30
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols)
        x = PAD + c * (CELL + GAP)
        y = head + r * (CELL + GAP)
        finishers = [tm for tm in teams if tm["counts"].get(t["id"], 0) >= t["qty"] and t["id"] not in tm.get("waiting", ())]
        first = next((tm for tm in teams if tm.get("first", {}).get(t["id"])), finishers[0] if finishers else None)
        locked = lockout and first is not None
        d.rounded_rectangle((x, y, x + CELL, y + CELL), radius=12, fill=_dim(first["color"], 0.3) if locked else CELL_BG,
                            outline=first["color"] if first else LINE, width=5 if first else 1)
        _tile_text(d, x, y, t, len(tiles), f_small, f_tile)

        # chips row (fixed team order so each team's chip never moves, even when standings change)
        chips = sorted(teams, key=lambda tm: tm.get("order", 0))
        n = max(1, len(chips))
        cw = (CELL - 16 - (n - 1) * 4) / n
        cy = y + CELL - chip_h - 8
        for k, tm in enumerate(chips):
            cx = x + 8 + k * (cw + 4)
            got = tm["counts"].get(t["id"], 0)
            box = (cx, cy, cx + cw, cy + chip_h)
            if locked and tm is not first:
                d.rounded_rectangle(box, radius=6, fill=(34, 36, 42), outline=(60, 63, 72), width=1)
                label, ink = "—", (110, 114, 124)
            elif t["id"] in tm.get("waiting", ()):   # has everything, an admin just hasn't approved it
                d.rounded_rectangle(box, radius=6, fill=_dim(tm["color"], 0.6), outline=tm["color"], width=2)
                label, ink = ("?" if cw < 60 else "WAITING"), TEXT
            elif got >= t["qty"]:
                d.rounded_rectangle(box, radius=6, fill=tm["color"])
                label, ink = ("✓" if cw < 46 else "DONE"), _ink(tm["color"])
            elif got > 0:
                d.rounded_rectangle(box, radius=6, fill=_dim(tm["color"]), outline=tm["color"], width=2)
                label, ink = (f"{100 * got // t['qty']}%" if t["qty"] >= 1000 else f"{got}/{t['qty']}"), TEXT
            else:
                d.rounded_rectangle(box, radius=6, outline=_dim(tm["color"], 0.6), width=2)
                label, ink = "", TEXT
            if label:
                font, size = f_chip, 14
                while size > 8 and d.textlength(label, font=font) > cw - 4:   # lots of teams means small boxes
                    size -= 1
                    font = _font(size)
                d.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), label, font=font, fill=ink, anchor="mm")

    return _save(img)


# Function: render
# Purpose: The purpose of this function is to draw one team's board, with their finished tiles filled in.
# Inputs: title, subtitle, tiles, counts, color, waiting (tiles that still need approval)
# Outputs: The image data
def render(title: str, subtitle: str, tiles: list, counts: dict[int, int], color=(46, 125, 72),
           waiting: set[int] = frozenset()) -> io.BytesIO:
    cols, rows = db.grid(len(tiles))
    head = 92
    w = PAD * 2 + cols * CELL + (cols - 1) * GAP
    h = head + rows * CELL + (rows - 1) * GAP + PAD
    img, d = _canvas(w, h, head, title, subtitle, 28)
    f_tile, f_small = _font(17), _font(15)
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols)
        x = PAD + c * (CELL + GAP)
        y = head + r * (CELL + GAP)
        got, need = counts.get(t["id"], 0), t["qty"]
        if got >= need and t["id"] not in waiting:
            d.rounded_rectangle((x, y, x + CELL, y + CELL), radius=12, fill=_dim(color, 0.75), outline=color, width=4)
        elif got > 0:
            d.rounded_rectangle((x, y, x + CELL, y + CELL), radius=12, fill=CELL_BG, outline=color, width=3)
        else:
            d.rounded_rectangle((x, y, x + CELL, y + CELL), radius=12, fill=CELL_BG)
        _tile_text(d, x, y, t, len(tiles), f_small, f_tile)
        status = "WAITING" if t["id"] in waiting else "DONE" if got >= need else f"{short(min(got, need))}/{short(need)}"
        d.text((x + CELL / 2, y + CELL - 14), status, font=f_tile, fill=TEXT, anchor="mb")
    return _save(img)
