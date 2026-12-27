# Banter
# Josh White
# Last Edited: 12/27/2026
# Purpose: Picks what the bot says about drops and deaths, writes the announcer's lines, and saves settings and
#   alerts.
# Notes: Lines about specific people are added in Discord with /banter add and stay in the database, never in
#   this file. {name} {item} {source} {value} {count} and {team} get filled in.

import json
import random
from datetime import datetime

import pytz

from services import bingo_db as db

EASTERN = pytz.timezone("US/Eastern")

SCHEMA = """
CREATE TABLE IF NOT EXISTS banter_lines (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, who INTEGER, match TEXT NOT NULL DEFAULT '', line TEXT NOT NULL,
    chance INTEGER NOT NULL DEFAULT 100);
CREATE TABLE IF NOT EXISTS deaths (
    id INTEGER PRIMARY KEY, discord_id INTEGER NOT NULL, killer TEXT, day TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, author INTEGER, at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

BIG_DROP = ["Oh shit, that's an expensive drop. GZ {name}!",
            "{value} for {name}. Drinks are on them.",
            "GZ {name}! Somebody check if they're buying gf.",
            "{name} just got {item}. I'm not jealous, you're jealous.",
            "Well, {name} is never going to shut up about this one. GZ!"]
DEATH = ["{name} died to {source}. LMAO.",
         "Rest in peace {name}. {source} says hi.",
         "{name} is dead. Sit.",
         "Somebody go get {name}'s stuff back from {source}."]
DEATH_AGAIN = ["Dude, {name} died again LMAO. That's {count} today.",
               "{name} is up to {count} deaths today. Is everything okay over there?",
               "Death number {count} today for {name}. They're going for the record."]
LEAD = ["{team} just took the lead!", "New leaders! {team} are on top now.", "{team} are in first. Everybody else, wake up."]
STREAK = ["That's {count} tiles in a row for {team}. Is anybody else playing?",
          "{count} straight for {team}. They're cooking.", "{team} won't stop. {count} in a row!"]
CLOSING = ["{team} are catching back up. Only {count} points off the lead.",
           "Don't look now, {team} are {count} points behind first."]
CARRY = ["{name} has {count}% of the points for {team}. Somebody check on their back.",
         "{team} is really just {name} and friends at this point. {count}% of the points."]
MORNING = ["Good morning everybody. Here's where we're at.", "Morning! Get off work and get on the grind.",
           "Rise and grind, OSC. Here's the board."]


# Function: init
# Purpose: The purpose of this function is to create the banter tables if they aren't there yet.
# Inputs: None
# Outputs: None
def init():
    with db.conn() as c:
        c.executescript(SCHEMA)


# Function: get_setting
# Purpose: The purpose of this function is to read a saved setting.
# Inputs: key, default
# Outputs: The setting as text, or the default if it was never set
def get_setting(key: str, default: str = "") -> str:
    with db.conn() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


# Function: set_setting
# Purpose: The purpose of this function is to save a setting.
# Inputs: key, value
# Outputs: None
def set_setting(key: str, value):
    with db.conn() as c:
        c.execute("INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, str(value)))


# Function: today
# Purpose: The purpose of this function is to get today's date in Eastern time.
# Inputs: None
# Outputs: The date as text, like 2026-12-27
def today() -> str:
    return datetime.now(EASTERN).date().isoformat()


# Function: muted
# Purpose: The purpose of this function is to check if someone asked the bot not to joke about them.
# Inputs: uid
# Outputs: True or False
def muted(uid: int | None) -> bool:
    return uid in json.loads(get_setting("optout", "[]"))


# Function: set_muted
# Purpose: The purpose of this function is to turn jokes about someone on or off.
# Inputs: uid, on
# Outputs: None
def set_muted(uid: int, on: bool):
    people = set(json.loads(get_setting("optout", "[]")))
    (people.add if on else people.discard)(uid)
    set_setting("optout", json.dumps(sorted(people)))


# Function: add_line
# Purpose: The purpose of this function is to save a new line for the bot to say.
# Inputs: kind, line, who, match, chance
# Outputs: The line ID
def add_line(kind: str, line: str, who: int | None = None, match: str = "", chance: int = 100) -> int:
    with db.conn() as c:
        return c.execute("INSERT INTO banter_lines(kind, who, match, line, chance) VALUES (?,?,?,?,?)",
                         (kind, who, match.strip().lower(), line, chance)).lastrowid


# Function: all_lines
# Purpose: The purpose of this function is to get every line that was added in Discord.
# Inputs: None
# Outputs: List of lines
def all_lines() -> list:
    with db.conn() as c:
        return c.execute("SELECT * FROM banter_lines ORDER BY id").fetchall()


# Function: remove_line
# Purpose: The purpose of this function is to delete a line.
# Inputs: line_id
# Outputs: True if it was there, False if not
def remove_line(line_id: int) -> bool:
    with db.conn() as c:
        return c.execute("DELETE FROM banter_lines WHERE id=?", (line_id,)).rowcount > 0


# Function: fill
# Purpose: The purpose of this function is to put the real names and numbers into a line.
# Inputs: line, **words
# Outputs: The finished line
def fill(line: str, **words) -> str:
    for k, v in words.items():
        line = line.replace("{" + k + "}", str(v))
    return line


# Function: _clean
# Purpose: The purpose of this function is to make names easier to match, so "theater" finds "Theatre of Blood".
# Inputs: text
# Outputs: The cleaned up text
def _clean(text: str) -> str:
    return text.lower().replace("theater", "theatre")


# Function: pick
# Purpose: The purpose of this function is to choose a line. Lines about that person win over lines for everybody.
# Inputs: kind, uid, about (item and boss names), general (False skips the lines for everybody), extra (built-in lines)
# Outputs: The line before it's filled in, or None if there's nothing to say
def pick(kind: str, uid: int | None, about: list[str], general: bool, extra: list[str]) -> str | None:
    if muted(uid):
        return None
    text = _clean(" | ".join(about))
    rows = [r for r in all_lines() if r["kind"] == kind and _clean(r["match"]) in text]
    mine = [r["line"] for r in rows if r["who"] == uid and random.randint(1, 100) <= r["chance"]]
    if mine:
        return random.choice(mine)
    if not general:
        return None
    lines = extra + [r["line"] for r in rows if r["who"] is None and random.randint(1, 100) <= r["chance"]]
    return random.choice(lines) if lines else None


# Function: drop_line
# Purpose: The purpose of this function is to comment on a drop. Everybody gets one for an expensive drop, and people
#   with their own lines can get one for any drop.
# Inputs: uid, name, items, source, total, value (the total written short, like 1.5M)
# Outputs: The comment, or None
def drop_line(uid: int | None, name: str, items: list[str], source: str, total: int, value: str) -> str | None:
    if get_setting("comments", "on") != "on":
        return None
    line = pick("drop", uid, items + [source], total >= int(get_setting("big_drop", "5000000")), BIG_DROP)
    return fill(line, name=name, item=items[0], source=source or "that", value=f"{value} gp") if line else None


# Function: death_line
# Purpose: The purpose of this function is to save a death and make fun of it.
# Inputs: uid, name, killer
# Outputs: The comment, or None if they opted out or comments are off
def death_line(uid: int, name: str, killer: str) -> str | None:
    with db.conn() as c:
        c.execute("INSERT INTO deaths(discord_id, killer, day, at) VALUES (?,?,?,?)", (uid, killer, today(), db.now()))
        n = c.execute("SELECT COUNT(*) FROM deaths WHERE discord_id=? AND day=?", (uid, today())).fetchone()[0]
    if get_setting("comments", "on") != "on":
        return None
    line = pick("death", uid, [killer], True, DEATH_AGAIN if n > 1 else DEATH)
    return fill(line, name=name, source=killer or "something", count=n) if line else None


# Function: announce
# Purpose: The purpose of this function is to save something the announcer or an admin said, so the website can show it.
# Inputs: kind, text, author
# Outputs: None
def announce(kind: str, text: str, author: int | None = None):
    with db.conn() as c:
        if kind == "alert":   # only one alert is up at a time
            c.execute("UPDATE announcements SET active=0 WHERE kind='alert'")
        c.execute("INSERT INTO announcements(kind, text, author, at) VALUES (?,?,?,?)", (kind, text, author, db.now()))


# Function: clear_alert
# Purpose: The purpose of this function is to take the admin alert down.
# Inputs: None
# Outputs: True if one was up, False if not
def clear_alert() -> bool:
    with db.conn() as c:
        return c.execute("UPDATE announcements SET active=0 WHERE kind='alert' AND active=1").rowcount > 0


# Function: announcer_line
# Purpose: The purpose of this function is to say something when a team finishes a tile: a new leader, a streak, a team
#   catching up, or someone carrying.
# Inputs: ev, team_id, tile, rows (the standings after the tile, best first), bonus (points for a row or column it
#   finished)
# Outputs: The line, or None if nothing interesting happened
def announcer_line(ev, team_id: int, tile, rows: list[dict], bonus: int = 0) -> str | None:
    if get_setting("announcer", "on") != "on" or len(rows) < 2:
        return None
    me = next(r for r in rows if r["team"]["id"] == team_id)
    others = max(r["points"] for r in rows if r is not me)
    words = {"team": me["name"]}
    streak = 0
    for tid in reversed([t for t, _ in db.completions(ev["id"])]):
        if tid != team_id:
            break
        streak += 1
    parts = db.contributions(ev["id"], team_id)
    top, pts = max(parts.items(), key=lambda x: x[1], default=(None, 0))
    tile_points = me["points"] - me["bonus"]
    share = round(100 * pts / tile_points) if tile_points else 0
    carry_key = f"carry:{ev['id']}:{team_id}"
    line = None
    if me["points"] > others and me["points"] - tile["points"] - bonus <= others and others > 0:
        line = fill(random.choice(LEAD), **words)
    elif streak >= 3:
        line = fill(random.choice(STREAK), count=streak, **words)
    elif me["done"] >= 5 and share >= 50 and top and not muted(top) and get_setting(carry_key) != today():
        set_setting(carry_key, today())
        line = fill(random.choice(CARRY), name=f"<@{top}>", count=share, **words)
    elif 0 < others - me["points"] <= 5:
        line = fill(random.choice(CLOSING), count=others - me["points"], **words)
    if line:
        announce("announcer", line)
    return line


# Function: morning_text
# Purpose: The purpose of this function is to write the good morning message with the standings.
# Inputs: ev, rows (the standings, best first)
# Outputs: The message
def morning_text(ev, rows: list[dict]) -> str:
    text = random.choice(MORNING) + f"\n**{ev['name']}**\n" + "\n".join(
        f"{i}. **{r['name']}**: {r['points']} pts, {r['done']} tiles" for i, r in enumerate(rows, start=1))
    if len(rows) > 1 and rows[0]["points"] == rows[1]["points"]:
        text += f"\n{rows[0]['name']} and {rows[1]['name']} are tied. Somebody do something."
    elif len(rows) > 1:
        text += f"\n{rows[0]['name']} are up by {rows[0]['points'] - rows[1]['points']}."
    announce("announcer", text)
    return text
