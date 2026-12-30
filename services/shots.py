# Screenshots
# Josh White
# Last Edited: 12/30/2026
# Purpose: Keeps the bot's own copy of every bingo screenshot, since Discord's picture links stop working after a while.
# Notes: They're saved in data/shots with random names. The website only shows them if SITE_SHOTS is on in .env, because a
#   screenshot can have somebody's private chat in it.

import io
import logging
import os
import secrets

from PIL import Image

from services import bingo_db as db

log = logging.getLogger("oscbot.shots")
FOLDER = os.path.join(os.path.dirname(db.DB_PATH), "shots")
BIGGEST = 1600   # longest side in pixels


# Function: init
# Purpose: The purpose of this function is to make the folder and the table if they aren't there yet.
# Inputs: None
# Outputs: None
def init():
    os.makedirs(FOLDER, exist_ok=True)
    with db.conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS shots (link TEXT PRIMARY KEY, file TEXT NOT NULL)")


# Function: save
# Purpose: The purpose of this function is to save a smaller copy of a screenshot.
# Inputs: link (the Discord message it was posted in), data (the picture)
# Outputs: None
def save(link: str | None, data: bytes | None):
    if not link or not data:
        return
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img.thumbnail((BIGGEST, BIGGEST))
        name = secrets.token_hex(12) + ".jpg"
        img.save(os.path.join(FOLDER, name), quality=80)
        with db.conn() as c:
            c.execute("INSERT OR REPLACE INTO shots(link, file) VALUES (?,?)", (link, name))
    except Exception as e:   # the drop still counts without it
        log.warning("Couldn't save a screenshot: %s", e)


# Function: files
# Purpose: The purpose of this function is to get every saved screenshot.
# Inputs: None
# Outputs: Dictionary of message link to file name
def files() -> dict[str, str]:
    with db.conn() as c:
        return {r["link"]: r["file"] for r in c.execute("SELECT link, file FROM shots")}
