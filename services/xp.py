# XP Tracking
# Josh White
# Last Edited: 12/27/2026
# Purpose: Keeps track of how much XP everybody gained since the bingo started, for the XP tiles.
# Notes: XP comes from the official hiscores, which count mobile too, and from Dink when somebody logs in. The
#   hiscores only change when a player logs out. XP never goes down, so the highest number seen is the right one.

import aiohttp

from services import bingo_db as db

HISCORES = "https://secure.runescape.com/m=hiscore_oldschool/index_lite.json"
SKILLS = ["overall", "attack", "defence", "strength", "hitpoints", "ranged", "prayer", "magic", "cooking",
          "woodcutting", "fletching", "fishing", "firemaking", "crafting", "smithing", "mining", "herblore", "agility",
          "thieving", "slayer", "farming", "runecraft", "hunter", "construction", "sailing"]
READY = "ready"   # saved like a skill once we have somebody's starting XP


# Function: short
# Purpose: The purpose of this function is to shorten a big number, like 1250000 to 1.25M.
# Inputs: n
# Outputs: The number as text
def short(n: int) -> str:
    for size, letter in ((1_000_000, "M"), (1_000, "K")):
        if n >= 10_000 and n >= size:
            return f"{int(n / size * 100) / 100:g}{letter}"   # rounds down so it never looks finished early
    return str(n)


# Function: fetch
# Purpose: The purpose of this function is to look a player up on the official hiscores.
# Inputs: session, rsn
# Outputs: Dictionary of skill to XP (empty if they aren't on there), or None if the hiscores didn't answer
async def fetch(session: aiohttp.ClientSession, rsn: str) -> dict[str, int] | None:
    try:
        async with session.get(HISCORES, params={"player": rsn}, timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status == 404:
                return {}
            if r.status != 200:
                return None
            data = await r.json(content_type=None)
        return {s["name"].lower(): int(s["xp"]) for s in data["skills"] if int(s["xp"]) >= 0}
    except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError):
        return None


# Function: from_dink
# Purpose: The purpose of this function is to pull the XP out of the message Dink sends when somebody logs in.
# Inputs: extra
# Outputs: Dictionary of skill to XP
def from_dink(extra: dict) -> dict[str, int]:
    skills = extra.get("skills") or {}
    out = {str(k).lower(): int(v) for k, v in (skills.get("experience") or {}).items()}
    if out and skills.get("totalExperience"):
        out["overall"] = int(skills["totalExperience"])
    return out


# Function: save
# Purpose: The purpose of this function is to save the XP somebody has right now. A lower number than before is old
#   news, so it gets skipped.
# Inputs: rsn, xp
# Outputs: None
def save(rsn: str, xp: dict[str, int]):
    with db.conn() as c:
        c.executemany("INSERT INTO xp_now(rsn_key, skill, xp) VALUES (?,?,?) ON CONFLICT(rsn_key, skill) "
                      "DO UPDATE SET xp=MAX(xp, excluded.xp)",
                      [(db.key(rsn), k, v) for k, v in xp.items() if k in SKILLS])


# Function: is_ready
# Purpose: The purpose of this function is to check if we have somebody's starting XP for a bingo.
# Inputs: event_id, rsn
# Outputs: True or False
def is_ready(event_id: int, rsn: str) -> bool:
    with db.conn() as c:
        return c.execute("SELECT 1 FROM xp_start WHERE event_id=? AND rsn_key=? AND skill=?",
                         (event_id, db.key(rsn), READY)).fetchone() is not None


# Function: set_start
# Purpose: The purpose of this function is to save somebody's XP right now as their starting XP for a bingo.
# Inputs: event_id, rsn
# Outputs: None
def set_start(event_id: int, rsn: str):
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO xp_start SELECT ?, rsn_key, skill, xp FROM xp_now WHERE rsn_key=?",
                  (event_id, db.key(rsn)))
        c.execute("INSERT OR IGNORE INTO xp_start VALUES (?,?,?,0)", (event_id, db.key(rsn), READY))


# Function: gained
# Purpose: The purpose of this function is to get how much XP somebody gained since the bingo started. A skill that
#   was too low for the hiscores at the start counts from the first time we see it.
# Inputs: event_id, rsn
# Outputs: Dictionary of skill to XP gained
def gained(event_id: int, rsn: str) -> dict[str, int]:
    if not is_ready(event_id, rsn):
        return {}
    set_start(event_id, rsn)
    with db.conn() as c:
        return {r["skill"]: r["xp"] - r["start"] for r in c.execute(
            "SELECT n.skill, n.xp, s.xp AS start FROM xp_now n JOIN xp_start s ON s.rsn_key=n.rsn_key "
            "AND s.skill=n.skill WHERE s.event_id=? AND n.rsn_key=?", (event_id, db.key(rsn)))}


# Function: counted
# Purpose: The purpose of this function is to get how much of somebody's XP already went toward a tile. XP an admin
#   took back still shows up here, so it doesn't get added again.
# Inputs: tile_id, rsn
# Outputs: The amount of XP
def counted(tile_id: int, rsn: str) -> int:
    with db.conn() as c:
        return c.execute("SELECT COALESCE(SUM(qty),0) FROM progress WHERE tile_id=? AND via='xp' AND rsn=?",
                         (tile_id, db.key(rsn))).fetchone()[0]


# Function: squash
# Purpose: The purpose of this function is to merge somebody's XP entries on a tile into the newest one, so the log
#   doesn't fill up.
# Inputs: team_id, tile_id, rsn
# Outputs: None
def squash(team_id: int, tile_id: int, rsn: str):
    where, who = "team_id=? AND tile_id=? AND rsn=? AND via='xp' AND undone=0", (team_id, tile_id, db.key(rsn))
    with db.conn() as c:
        newest, total = c.execute(f"SELECT MAX(id), SUM(qty) FROM progress WHERE {where}", who).fetchone()
        if newest:
            c.execute(f"DELETE FROM progress WHERE {where} AND id<?", (*who, newest))
            c.execute("UPDATE progress SET qty=? WHERE id=?", (total, newest))
