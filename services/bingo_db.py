# Bingo Database
# Josh White
# Last Edited: 12/30/2026
# Purpose: Stores and reads everything for bingo in SQLite: events, teams, tiles, progress, submissions and
#   linked names.
# Notes: Tile types are drop (items and pets), kc (boss kills), xp (XP the whole team gains), set (one of each item,
#   approved one at a time) and manual (approved submissions). qty is how many a team needs, points is what the tile is
#   worth, source is which bosses a drop has to come from (empty means any). The current event is the newest one that
#   hasn't ended. An event goes setup, active, checking (over, but admins are still approving) and ended. Bonus tiles
#   (pets and jars) are worth points but aren't on the board.

import fnmatch
import json
import math
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone

LIVE = ("active", "checking")   # when things can still be approved
BONUS_POS = 10000               # bonus tiles are numbered from here so they never mix with the board
DB_PATH = os.getenv("OSC_DB_PATH") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "oscbot.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS rsn_links (
    discord_id INTEGER NOT NULL, rsn TEXT NOT NULL, rsn_key TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'setup',
    channel_id INTEGER, leaderboard_msg_id INTEGER, created_by INTEGER,
    created_at TEXT, started_at TEXT, ended_at TEXT);
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, name TEXT NOT NULL, board_msg_id INTEGER);
CREATE TABLE IF NOT EXISTS team_members (team_id INTEGER NOT NULL, discord_id INTEGER NOT NULL,
    PRIMARY KEY (team_id, discord_id));
CREATE TABLE IF NOT EXISTS tiles (
    id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, pos INTEGER NOT NULL, name TEXT NOT NULL,
    type TEXT NOT NULL, match TEXT NOT NULL DEFAULT '[]', qty INTEGER NOT NULL DEFAULT 1,
    points INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS progress (
    id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, team_id INTEGER NOT NULL, tile_id INTEGER NOT NULL,
    discord_id INTEGER, rsn TEXT, item TEXT, qty INTEGER NOT NULL DEFAULT 1, via TEXT NOT NULL,
    proof_url TEXT, at TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, team_id INTEGER NOT NULL, tile_id INTEGER NOT NULL,
    discord_id INTEGER NOT NULL, qty INTEGER NOT NULL DEFAULT 1, note TEXT, proof_url TEXT,
    status TEXT NOT NULL DEFAULT 'pending', reviewed_by INTEGER, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS picks (
    id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, team_id INTEGER NOT NULL, discord_id INTEGER NOT NULL,
    rsn TEXT, item TEXT NOT NULL, tile_ids TEXT NOT NULL, proof_url TEXT, channel_id INTEGER, message_id INTEGER,
    status TEXT NOT NULL DEFAULT 'waiting', at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, team_id INTEGER NOT NULL, tile_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting', link TEXT, reviewed_by INTEGER, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sheet_boxes (event_id INTEGER NOT NULL, team_id INTEGER NOT NULL, tile_id INTEGER NOT NULL,
    boxes TEXT NOT NULL, PRIMARY KEY (event_id, team_id, tile_id));
CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS dink_links (
    discord_id INTEGER PRIMARY KEY, token TEXT NOT NULL UNIQUE, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS xp_now (rsn_key TEXT NOT NULL, skill TEXT NOT NULL, xp INTEGER NOT NULL,
    PRIMARY KEY (rsn_key, skill));
CREATE TABLE IF NOT EXISTS xp_start (event_id INTEGER NOT NULL, rsn_key TEXT NOT NULL, skill TEXT NOT NULL,
    xp INTEGER NOT NULL, PRIMARY KEY (event_id, rsn_key, skill));
"""


# Function: now
# Purpose: The purpose of this function is to get the current time in UTC.
# Inputs: None
# Outputs: The time as text
def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# Function: conn
# Purpose: The purpose of this function is to open the database file.
# Inputs: None
# Outputs: The database connection
def conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


MIGRATIONS = [   # columns added after the first version; ALTER fails harmlessly if already there
    "ALTER TABLE teams ADD COLUMN color TEXT",
    "ALTER TABLE teams ADD COLUMN drops_channel_id INTEGER",
    "ALTER TABLE events ADD COLUMN drops_channel_id INTEGER",
    "ALTER TABLE events ADD COLUMN category_id INTEGER",
    "ALTER TABLE teams ADD COLUMN role_id INTEGER",
    "ALTER TABLE teams ADD COLUMN chat_channel_id INTEGER",
    "ALTER TABLE teams ADD COLUMN voice_channel_id INTEGER",
    "ALTER TABLE events ADD COLUMN lockout INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE teams ADD COLUMN emoji TEXT",
    "ALTER TABLE events ADD COLUMN password TEXT",
    "ALTER TABLE submissions ADD COLUMN picture TEXT",
    "ALTER TABLE events ADD COLUMN line_points INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE tiles ADD COLUMN source TEXT NOT NULL DEFAULT '[]'",
    "ALTER TABLE submissions ADD COLUMN part TEXT",
    "ALTER TABLE submissions ADD COLUMN link TEXT",
    "ALTER TABLE tiles ADD COLUMN bonus INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE tiles ADD COLUMN code TEXT",
    "ALTER TABLE events ADD COLUMN approval INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE events ADD COLUMN sheet_id TEXT",
    "ALTER TABLE progress ADD COLUMN link TEXT",
    "ALTER TABLE picks ADD COLUMN link TEXT",
]


# Function: init
# Purpose: The purpose of this function is to create the tables, and add any columns that are missing from older
#   versions.
# Inputs: None
# Outputs: None
def init():
    with conn() as c:
        c.executescript(SCHEMA)
        for sql in MIGRATIONS:
            try:
                c.execute(sql)
            except sqlite3.OperationalError:
                pass


# ---------------------------------------------------------------- RSN links
# Function: key
# Purpose: The purpose of this function is to clean up a RuneScape name so different spellings match. Spaces,
#   underscores and dashes count as the same.
# Inputs: rsn
# Outputs: The cleaned up name
def key(rsn: str) -> str:
    return rsn.strip().lower().replace("_", " ").replace("-", " ").replace(" ", " ")


# Function: link_rsn
# Purpose: The purpose of this function is to link a RuneScape name to a Discord user.
# Inputs: discord_id, rsn
# Outputs: None
def link_rsn(discord_id: int, rsn: str):
    with conn() as c:
        c.execute("DELETE FROM rsn_links WHERE rsn_key=?", (key(rsn),))
        c.execute("INSERT INTO rsn_links(discord_id, rsn, rsn_key) VALUES (?,?,?)", (discord_id, rsn.strip(), key(rsn)))


# Function: unlink_rsn
# Purpose: The purpose of this function is to remove a linked name.
# Inputs: rsn
# Outputs: True if it was linked, False if not
def unlink_rsn(rsn: str) -> bool:
    with conn() as c:
        return c.execute("DELETE FROM rsn_links WHERE rsn_key=?", (key(rsn),)).rowcount > 0


# Function: rsns_for
# Purpose: The purpose of this function is to get all the names linked to a Discord user.
# Inputs: discord_id
# Outputs: List of names
def rsns_for(discord_id: int) -> list[str]:
    with conn() as c:
        return [r["rsn"] for r in c.execute("SELECT rsn FROM rsn_links WHERE discord_id=?", (discord_id,))]


# Function: discord_for
# Purpose: The purpose of this function is to find who a RuneScape name belongs to.
# Inputs: rsn
# Outputs: The Discord user ID, or None
def discord_for(rsn: str) -> int | None:
    with conn() as c:
        r = c.execute("SELECT discord_id FROM rsn_links WHERE rsn_key=?", (key(rsn),)).fetchone()
    return r["discord_id"] if r else None


# ---------------------------------------------------------------- personal Dink links
# Function: dink_token
# Purpose: The purpose of this function is to get the secret part of somebody's personal Dink link, and make one if they
#   don't have it yet.
# Inputs: discord_id, new (True throws the old one out)
# Outputs: The token
def dink_token(discord_id: int, new: bool = False) -> str:
    with conn() as c:
        if new:
            c.execute("DELETE FROM dink_links WHERE discord_id=?", (discord_id,))
        c.execute("INSERT OR IGNORE INTO dink_links(discord_id, token) VALUES (?,?)",
                  (discord_id, secrets.token_urlsafe(18)))
        return c.execute("SELECT token FROM dink_links WHERE discord_id=?", (discord_id,)).fetchone()["token"]


# Function: token_owner
# Purpose: The purpose of this function is to find who a personal Dink link belongs to.
# Inputs: token, used (True remembers that Dink sent something through it)
# Outputs: The Discord user ID, or None
def token_owner(token: str, used: bool = False) -> int | None:
    with conn() as c:
        r = c.execute("SELECT discord_id FROM dink_links WHERE token=?", (token,)).fetchone()
        if r and used:
            c.execute("UPDATE dink_links SET used=1 WHERE token=? AND used=0", (token,))
    return r["discord_id"] if r else None


# Function: uses_own_link
# Purpose: The purpose of this function is to check if somebody's Dink already works through their personal link.
# Inputs: discord_id
# Outputs: True or False
def uses_own_link(discord_id: int) -> bool:
    with conn() as c:
        return c.execute("SELECT 1 FROM dink_links WHERE discord_id=? AND used=1", (discord_id,)).fetchone() is not None


# ---------------------------------------------------------------- events
# Function: current_event
# Purpose: The purpose of this function is to get the bingo that's being set up or running.
# Inputs: None
# Outputs: The event, or None
def current_event() -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM events WHERE status!='ended' ORDER BY id DESC LIMIT 1").fetchone()


# Function: get_event
# Purpose: The purpose of this function is to get a bingo by its ID.
# Inputs: event_id
# Outputs: The event, or None
def get_event(event_id: int) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()


# Function: last_event
# Purpose: The purpose of this function is to get the newest bingo, even if it ended.
# Inputs: None
# Outputs: The event, or None
def last_event() -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone()


# Function: create_event
# Purpose: The purpose of this function is to save a new bingo.
# Inputs: name, channel_id, created_by
# Outputs: The new event ID
def create_event(name: str, channel_id: int, created_by: int) -> int:
    with conn() as c:
        return c.execute("INSERT INTO events(name, channel_id, created_by, created_at) VALUES (?,?,?,?)",
                         (name, channel_id, created_by, now())).lastrowid


# Function: set_event
# Purpose: The purpose of this function is to change fields on a bingo.
# Inputs: event_id, **fields
# Outputs: None
def set_event(event_id: int, **fields):
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE events SET {cols} WHERE id=?", (*fields.values(), event_id))


# ---------------------------------------------------------------- teams
# Function: teams
# Purpose: The purpose of this function is to get all the teams in a bingo.
# Inputs: event_id
# Outputs: List of teams
def teams(event_id: int) -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute("SELECT * FROM teams WHERE event_id=? ORDER BY id", (event_id,)).fetchall()


# Function: team_by_name
# Purpose: The purpose of this function is to find a team by its name.
# Inputs: event_id, name
# Outputs: The team, or None
def team_by_name(event_id: int, name: str) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM teams WHERE event_id=? AND lower(name)=lower(?)", (event_id, name.strip())).fetchone()


# Function: set_team
# Purpose: The purpose of this function is to make a team or replace its members. A person can only be on one
#   team per bingo.
# Inputs: event_id, name, member_ids, color, drops_channel_id
# Outputs: The team ID
def set_team(event_id: int, name: str, member_ids: list[int], color: str | None = None,
             drops_channel_id: int | None = None) -> int:
    with conn() as c:
        row = c.execute("SELECT id FROM teams WHERE event_id=? AND lower(name)=lower(?)", (event_id, name.strip())).fetchone()
        tid = row["id"] if row else c.execute("INSERT INTO teams(event_id, name) VALUES (?,?)",
                                              (event_id, name.strip())).lastrowid
        if color is not None:
            c.execute("UPDATE teams SET color=? WHERE id=?", (color, tid))
        if drops_channel_id is not None:
            c.execute("UPDATE teams SET drops_channel_id=? WHERE id=?", (drops_channel_id or None, tid))
        c.execute("DELETE FROM team_members WHERE team_id=?", (tid,))
        for uid in member_ids:
            c.execute("DELETE FROM team_members WHERE discord_id=? AND team_id IN (SELECT id FROM teams WHERE event_id=?)",
                      (uid, event_id))
            c.execute("INSERT OR IGNORE INTO team_members(team_id, discord_id) VALUES (?,?)", (tid, uid))
        return tid


# Function: set_team_fields
# Purpose: The purpose of this function is to change fields on a team.
# Inputs: team_id, **fields
# Outputs: None
def set_team_fields(team_id: int, **fields):
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE teams SET {cols} WHERE id=?", (*fields.values(), team_id))


# Function: add_member
# Purpose: The purpose of this function is to put someone on a team, and take them off any other team in that
#   bingo.
# Inputs: event_id, team_id, discord_id
# Outputs: None
def add_member(event_id: int, team_id: int, discord_id: int):
    with conn() as c:
        c.execute("DELETE FROM team_members WHERE discord_id=? AND team_id IN (SELECT id FROM teams WHERE event_id=?)",
                  (discord_id, event_id))
        c.execute("INSERT OR IGNORE INTO team_members(team_id, discord_id) VALUES (?,?)", (team_id, discord_id))


# Function: remove_member
# Purpose: The purpose of this function is to take someone off a team.
# Inputs: team_id, discord_id
# Outputs: True if they were on it, False if not
def remove_member(team_id: int, discord_id: int) -> bool:
    with conn() as c:
        return c.execute("DELETE FROM team_members WHERE team_id=? AND discord_id=?", (team_id, discord_id)).rowcount > 0


# Function: get_team
# Purpose: The purpose of this function is to get a team by its ID.
# Inputs: team_id
# Outputs: The team, or None
def get_team(team_id: int) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM teams WHERE id=?", (team_id,)).fetchone()


# Function: delete_team
# Purpose: The purpose of this function is to delete a team and its member list.
# Inputs: team_id
# Outputs: None
def delete_team(team_id: int):
    with conn() as c:
        c.execute("DELETE FROM team_members WHERE team_id=?", (team_id,))
        c.execute("DELETE FROM teams WHERE id=?", (team_id,))


# Function: members
# Purpose: The purpose of this function is to get everyone on a team.
# Inputs: team_id
# Outputs: List of Discord user IDs
def members(team_id: int) -> list[int]:
    with conn() as c:
        return [r["discord_id"] for r in c.execute("SELECT discord_id FROM team_members WHERE team_id=?", (team_id,))]


# Function: team_for
# Purpose: The purpose of this function is to find which team someone is on.
# Inputs: event_id, discord_id
# Outputs: The team, or None
def team_for(event_id: int, discord_id: int) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("""SELECT t.* FROM teams t JOIN team_members m ON m.team_id=t.id
                            WHERE t.event_id=? AND m.discord_id=?""", (event_id, discord_id)).fetchone()


# ---------------------------------------------------------------- tiles
# Function: tiles
# Purpose: The purpose of this function is to get all the tiles on the board, in order.
# Inputs: event_id
# Outputs: List of tiles
def tiles(event_id: int) -> list[sqlite3.Row]:
    return [t for t in all_tiles(event_id) if not t["bonus"]]


# Function: all_tiles
# Purpose: The purpose of this function is to get the tiles on the board and the bonus ones after them.
# Inputs: event_id
# Outputs: List of tiles
def all_tiles(event_id: int) -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute("SELECT * FROM tiles WHERE event_id=? ORDER BY pos", (event_id,)).fetchall()


# Function: grid
# Purpose: The purpose of this function is to work out the grid size for a number of tiles.
# Inputs: n
# Outputs: The columns and rows
def grid(n: int) -> tuple[int, int]:
    cols = max(1, math.ceil(math.sqrt(n)))
    return cols, max(1, math.ceil(n / cols))


# Function: label
# Purpose: The purpose of this function is to get what a tile is called, like H3 on the board or Bonus P01. A bonus
#   says so because P10 could be a pet or a spot on the board.
# Inputs: t (anything with a pos, code and event_id), n (how many tiles are on the board, looked up if it's not given)
# Outputs: The name
def label(t, n: int | None = None) -> str:
    if t["code"]:
        return f"Bonus {t['code']}"
    if n is None:
        with conn() as c:
            n = c.execute("SELECT COUNT(*) FROM tiles WHERE event_id=? AND bonus=0", (t["event_id"],)).fetchone()[0]
    row, col = divmod(t["pos"] - 1, grid(n)[0])
    return ("" if col < 26 else chr(64 + col // 26)) + chr(65 + col % 26) + str(row + 1)


# Function: add_tile
# Purpose: The purpose of this function is to add a tile to the end of the board.
# Inputs: event_id, name, type_, match, qty, points, source (bosses a drop has to come from, empty for any),
#   bonus (True keeps it off the board), code (what a bonus is called, like P01)
# Outputs: The new tile's position
def add_tile(event_id: int, name: str, type_: str, match: list[str], qty: int, points: int,
             source: list[str] | None = None, bonus: bool = False, code: str = "") -> int:
    with conn() as c:
        pos = c.execute("SELECT COALESCE(MAX(pos),?) FROM tiles WHERE event_id=? AND bonus=?",
                        (BONUS_POS if bonus else 0, event_id, int(bonus))).fetchone()[0] + 1
        code = (code.strip().upper() or f"BONUS{pos - BONUS_POS}") if bonus else None
        c.execute("INSERT INTO tiles(event_id,pos,name,type,match,qty,points,source,bonus,code) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (event_id, pos, name.strip(), type_, json.dumps([m.strip().lower() for m in match if m.strip()]),
                   max(1, qty), points, json.dumps([s.strip().lower() for s in source or [] if s.strip()]),
                   int(bonus), code))
        return pos


# Function: remove_tile
# Purpose: The purpose of this function is to delete a tile and shift the rest down so there's no gap.
# Inputs: event_id, pos
# Outputs: True if it was there, False if not
def remove_tile(event_id: int, pos: int) -> bool:
    with conn() as c:
        ok = c.execute("DELETE FROM tiles WHERE event_id=? AND pos=?", (event_id, pos)).rowcount > 0
        if ok and pos <= BONUS_POS:   # close the gap so positions stay 1..n
            c.execute("UPDATE tiles SET pos=pos-1 WHERE event_id=? AND bonus=0 AND pos>?", (event_id, pos))
        return ok


# Function: tile_by_pos
# Purpose: The purpose of this function is to get a tile by its number on the board.
# Inputs: event_id, pos
# Outputs: The tile, or None
def tile_by_pos(event_id: int, pos: int) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM tiles WHERE event_id=? AND pos=?", (event_id, pos)).fetchone()


# Function: tile_by_id
# Purpose: The purpose of this function is to get a tile by its ID.
# Inputs: tile_id
# Outputs: The tile, or None
def tile_by_id(tile_id: int) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM tiles WHERE id=?", (tile_id,)).fetchone()


# Function: patterns
# Purpose: The purpose of this function is to get the item or boss names a tile accepts.
# Inputs: tile
# Outputs: List of names
def patterns(tile) -> list[str]:
    return json.loads(tile["match"] or "[]")


# Function: sources
# Purpose: The purpose of this function is to get the bosses a tile's drop has to come from.
# Inputs: tile
# Outputs: List of names, empty if it can come from anywhere
def sources(tile) -> list[str]:
    return json.loads(tile["source"] or "[]")


# Function: plain
# Purpose: The purpose of this function is to clean up a name so small differences still match, like curly apostrophes
#   or "The" in front.
# Inputs: name
# Outputs: The cleaned up name
def plain(name: str) -> str:
    return name.strip().lower().replace("\u2019", "'").removeprefix("the ")


# Function: matches
# Purpose: The purpose of this function is to check if an item or boss name counts for a tile.
# Inputs: tile, name
# Outputs: True or False
def matches(tile, name: str) -> bool:
    return any(fnmatch.fnmatchcase(plain(name), plain(p)) for p in patterns(tile))


# Function: from_source
# Purpose: The purpose of this function is to check if a drop came from the right boss for a tile.
# Inputs: tile, source
# Outputs: True or False
def from_source(tile, source: str) -> bool:
    wanted = sources(tile)
    return not wanted or any(fnmatch.fnmatchcase(plain(source), plain(s)) for s in wanted)


# ---------------------------------------------------------------- progress
# Function: add_progress
# Purpose: The purpose of this function is to save one progress entry.
# Inputs: event_id, team_id, tile_id, discord_id, rsn, item, qty, via, proof_url, link (the message with the proof)
# Outputs: The entry ID
def add_progress(event_id, team_id, tile_id, discord_id, rsn, item, qty, via, proof_url=None, link=None) -> int:
    with conn() as c:
        return c.execute("""INSERT INTO progress(event_id,team_id,tile_id,discord_id,rsn,item,qty,via,proof_url,link,at)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                         (event_id, team_id, tile_id, discord_id, rsn, item, qty, via, proof_url, link, now())).lastrowid


# Function: undo_progress
# Purpose: The purpose of this function is to mark a progress entry as undone so it stops counting. If that leaves the
#   tile unfinished, its approval goes away too.
# Inputs: entry_id
# Outputs: The entry, or None if it's not there
def undo_progress(entry_id: int) -> sqlite3.Row | None:
    with conn() as c:
        row = c.execute("SELECT * FROM progress WHERE id=? AND undone=0", (entry_id,)).fetchone()
        if row:
            c.execute("UPDATE progress SET undone=1 WHERE id=?", (entry_id,))
            c.execute("""UPDATE reviews SET status='void' WHERE team_id=? AND tile_id=? AND status IN ('waiting','approved')
                         AND (SELECT COALESCE(SUM(qty),0) FROM progress WHERE team_id=? AND tile_id=? AND undone=0)
                             < (SELECT qty FROM tiles WHERE id=?)""",
                      (row["team_id"], row["tile_id"], row["team_id"], row["tile_id"], row["tile_id"]))
        return row


# Function: recent_progress
# Purpose: The purpose of this function is to get the newest progress entries.
# Inputs: event_id, limit
# Outputs: List of entries, newest first
def recent_progress(event_id: int, limit: int = 15) -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute("""SELECT p.*, t.name AS team, ti.name AS tile, ti.pos AS pos, ti.code AS code FROM progress p
                            JOIN teams t ON t.id=p.team_id JOIN tiles ti ON ti.id=p.tile_id
                            WHERE p.event_id=? AND p.undone=0 ORDER BY p.id DESC LIMIT ?""", (event_id, limit)).fetchall()


# Function: team_counts
# Purpose: The purpose of this function is to add up a team's progress on every tile.
# Inputs: event_id, team_id
# Outputs: Dictionary of tile ID to amount
def team_counts(event_id: int, team_id: int) -> dict[int, int]:
    with conn() as c:
        rows = c.execute("""SELECT tile_id, SUM(qty) AS n FROM progress
                            WHERE event_id=? AND team_id=? AND undone=0 GROUP BY tile_id""", (event_id, team_id))
        return {r["tile_id"]: r["n"] for r in rows}


# Function: finished
# Purpose: The purpose of this function is to split the tiles a team has everything for into the ones that count and the
#   ones an admin still has to approve. Things admins already looked at, boss kills and XP don't need it.
# Inputs: ev, team_id
# Outputs: Set of tile IDs that are done, and set of tile IDs waiting for approval
def finished(ev, team_id: int) -> tuple[set[int], set[int]]:
    counts = team_counts(ev["id"], team_id)
    full = {t["id"]: t for t in all_tiles(ev["id"]) if counts.get(t["id"], 0) >= t["qty"]}
    if not ev["approval"]:
        return set(full), set()
    with conn() as c:
        auto = {r[0] for r in c.execute("SELECT DISTINCT tile_id FROM progress WHERE event_id=? AND team_id=? AND undone=0 "
                                        "AND via='dink'", (ev["id"], team_id))}
        ok = {r[0] for r in c.execute("SELECT tile_id FROM reviews WHERE event_id=? AND team_id=? AND status='approved'",
                                      (ev["id"], team_id))}
    waiting = {i for i, t in full.items() if t["type"] == "drop" and i in auto and i not in ok}
    return set(full) - waiting, waiting


# Function: first_finishers
# Purpose: The purpose of this function is to work out which team finished each tile first, by replaying the
#   progress in order.
# Inputs: event_id
# Outputs: Dictionary of tile ID to team ID
def first_finishers(event_id: int) -> dict[int, int]:
    qty = {t["id"]: t["qty"] for t in tiles(event_id)}
    run: dict[tuple[int, int], int] = {}
    first: dict[int, int] = {}
    with conn() as c:
        rows = c.execute("SELECT team_id, tile_id, qty FROM progress WHERE event_id=? AND undone=0 ORDER BY id",
                         (event_id,)).fetchall()
    for r in rows:
        k = (r["team_id"], r["tile_id"])
        run[k] = run.get(k, 0) + r["qty"]
        if r["tile_id"] not in first and run[k] >= qty.get(r["tile_id"], 10**9):
            first[r["tile_id"]] = r["team_id"]
    return first


# Function: open_tiles
# Purpose: The purpose of this function is to narrow a list of tiles down to the ones a team can still use a drop on.
# Inputs: event_id, team_id, tile_ids
# Outputs: List of tiles, in board order
def open_tiles(event_id: int, team_id: int, tile_ids: list[int]) -> list[sqlite3.Row]:
    counts, ev = team_counts(event_id, team_id), get_event(event_id)
    taken = first_finishers(event_id) if ev and ev["lockout"] else {}
    return [t for t in all_tiles(event_id) if t["id"] in tile_ids and counts.get(t["id"], 0) < t["qty"]
            and taken.get(t["id"], team_id) == team_id]


# Function: parts_left
# Purpose: The purpose of this function is to get the items a team still needs for a set tile.
# Inputs: event_id, team_id, tile
# Outputs: List of names
def parts_left(event_id: int, team_id: int, tile) -> list[str]:
    with conn() as c:
        have = {plain(r["item"] or "") for r in c.execute(
            "SELECT item FROM progress WHERE event_id=? AND team_id=? AND tile_id=? AND undone=0",
            (event_id, team_id, tile["id"]))}
    return [p for p in patterns(tile) if plain(p) not in have]


# Function: completions
# Purpose: The purpose of this function is to list every tile finish in the order it happened. Ones that still need
#   approval are left out.
# Inputs: event_id
# Outputs: List of (team ID, tile ID), oldest first
def completions(event_id: int) -> list[tuple[int, int]]:
    qty = {t["id"]: t["qty"] for t in tiles(event_id)}
    run: dict[tuple[int, int], int] = {}
    out = []
    with conn() as c:
        rows = c.execute("SELECT team_id, tile_id, qty FROM progress WHERE event_id=? AND undone=0 ORDER BY id",
                         (event_id,)).fetchall()
    for r in rows:
        k, need = (r["team_id"], r["tile_id"]), qty.get(r["tile_id"], 10**9)
        before = run.get(k, 0)
        run[k] = before + r["qty"]
        if before < need <= run[k]:
            out.append(k)
    done = {t["id"]: finished(get_event(event_id), t["id"])[0] for t in teams(event_id)}
    return [(team, tile) for team, tile in out if tile in done.get(team, ())]


# Function: tile_people
# Purpose: The purpose of this function is to get how much each person on a team did on one tile.
# Inputs: event_id, team_id, tile_id
# Outputs: List of (Discord user ID, amount), most first
def tile_people(event_id: int, team_id: int, tile_id: int) -> list[tuple[int, int]]:
    with conn() as c:
        return [(r["discord_id"], r["n"]) for r in c.execute(
            """SELECT discord_id, SUM(qty) AS n FROM progress WHERE event_id=? AND team_id=? AND tile_id=? AND undone=0
               AND discord_id IS NOT NULL AND via!='admin' GROUP BY discord_id ORDER BY n DESC""",
            (event_id, team_id, tile_id))]


# Function: contributions
# Purpose: The purpose of this function is to split a team's points between its players. Each finished tile is split
#   by how much of it they did.
# Inputs: event_id, team_id
# Outputs: Dictionary of Discord user ID to points
def contributions(event_id: int, team_id: int) -> dict[int, float]:
    counts, out = team_counts(event_id, team_id), {}
    ok = finished(get_event(event_id), team_id)[0]
    done = {t["id"]: t["points"] / counts[t["id"]] for t in all_tiles(event_id) if t["id"] in ok}
    with conn() as c:
        rows = c.execute("""SELECT discord_id, tile_id, SUM(qty) AS n FROM progress WHERE event_id=? AND team_id=?
                            AND undone=0 AND discord_id IS NOT NULL AND via!='admin' GROUP BY discord_id, tile_id""",
                         (event_id, team_id)).fetchall()
    for r in rows:
        if r["tile_id"] in done:
            out[r["discord_id"]] = out.get(r["discord_id"], 0) + r["n"] * done[r["tile_id"]]
    return out


# ---------------------------------------------------------------- manual submissions
# Function: add_submission
# Purpose: The purpose of this function is to save a submission for the admins to review.
# Inputs: event_id, team_id, tile_id, discord_id, qty, note, proof_url, picture, part (which item, for set tiles)
# Outputs: The submission ID
def add_submission(event_id, team_id, tile_id, discord_id, qty, note, proof_url, picture=None, part=None) -> int:
    with conn() as c:
        return c.execute("""INSERT INTO submissions(event_id,team_id,tile_id,discord_id,qty,note,proof_url,picture,
                            part,at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                         (event_id, team_id, tile_id, discord_id, qty, note, proof_url, picture, part, now())).lastrowid


# Function: get_submission
# Purpose: The purpose of this function is to get a submission by its ID.
# Inputs: sub_id
# Outputs: The submission, or None
def get_submission(sub_id: int) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM submissions WHERE id=?", (sub_id,)).fetchone()


# Function: review_submission
# Purpose: The purpose of this function is to mark a submission as approved or denied.
# Inputs: sub_id, status, reviewer
# Outputs: True if it worked, False if it was already reviewed
def review_submission(sub_id: int, status: str, reviewer: int) -> bool:
    with conn() as c:
        return c.execute("UPDATE submissions SET status=?, reviewed_by=? WHERE id=? AND status='pending'",
                         (status, reviewer, sub_id)).rowcount > 0


# Function: expire_submissions
# Purpose: The purpose of this function is to throw out everything still waiting for review in a bingo.
# Inputs: event_id
# Outputs: How many were thrown out
def expire_submissions(event_id: int) -> int:
    with conn() as c:
        return c.execute("UPDATE submissions SET status='expired' WHERE event_id=? AND status='pending'",
                         (event_id,)).rowcount


# Function: same_picture
# Purpose: The purpose of this function is to check if the exact same screenshot was already sent in this bingo.
# Inputs: event_id, picture
# Outputs: True or False
def same_picture(event_id: int, picture: str) -> bool:
    with conn() as c:
        return c.execute("SELECT 1 FROM submissions WHERE event_id=? AND picture=? AND status!='denied'",
                         (event_id, picture)).fetchone() is not None


# ---------------------------------------------------------------- approvals (finished tiles from Dink)
# Function: add_review
# Purpose: The purpose of this function is to save a finished tile that an admin has to approve.
# Inputs: event_id, team_id, tile_id
# Outputs: The review ID
def add_review(event_id: int, team_id: int, tile_id: int) -> int:
    with conn() as c:
        return c.execute("INSERT INTO reviews(event_id,team_id,tile_id,at) VALUES (?,?,?,?)",
                         (event_id, team_id, tile_id, now())).lastrowid


# Function: get_review
# Purpose: The purpose of this function is to get a review by its ID.
# Inputs: review_id
# Outputs: The review, or None
def get_review(review_id: int) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM reviews WHERE id=?", (review_id,)).fetchone()


# Function: approve
# Purpose: The purpose of this function is to approve a finished tile.
# Inputs: review_id, reviewer
# Outputs: True if it worked, False if somebody already did it or the tile changed
def approve(review_id: int, reviewer: int) -> bool:
    with conn() as c:
        return c.execute("UPDATE reviews SET status='approved', reviewed_by=? WHERE id=? AND status='waiting'",
                         (reviewer, review_id)).rowcount > 0


# Function: set_link
# Purpose: The purpose of this function is to remember which message is asking about something, so admins can jump to it.
# Inputs: table (reviews, submissions or picks), row_id, link
# Outputs: None
def set_link(table: str, row_id: int, link: str):
    assert table in ("reviews", "submissions", "picks")
    with conn() as c:
        c.execute(f"UPDATE {table} SET link=? WHERE id=?", (link, row_id))


# Function: waiting_reviews
# Purpose: The purpose of this function is to get everything admins still have to look at, oldest first.
# Inputs: event_id
# Outputs: List of finished tiles and submissions
def waiting_reviews(event_id: int) -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute("""SELECT team_id, tile_id, link, at FROM reviews WHERE event_id=? AND status='waiting' UNION ALL
                            SELECT team_id, tile_id, link, at FROM submissions WHERE event_id=? AND status='pending'
                            ORDER BY at""", (event_id, event_id)).fetchall()


# Function: entries
# Purpose: The purpose of this function is to get everything that counted for a team on one tile.
# Inputs: team_id, tile_id
# Outputs: List of progress entries, oldest first
def entries(team_id: int, tile_id: int) -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute("SELECT * FROM progress WHERE team_id=? AND tile_id=? AND undone=0 ORDER BY id",
                         (team_id, tile_id)).fetchall()


# ---------------------------------------------------------------- picks (one drop that fits more than one tile)
# Function: add_pick
# Purpose: The purpose of this function is to save a drop that's waiting for the player to choose a tile.
# Inputs: event_id, team_id, discord_id, rsn, item, tile_ids, proof_url, link
# Outputs: The pick ID
def add_pick(event_id, team_id, discord_id, rsn, item, tile_ids, proof_url=None, link=None) -> int:
    with conn() as c:
        return c.execute("""INSERT INTO picks(event_id,team_id,discord_id,rsn,item,tile_ids,proof_url,link,at)
                            VALUES (?,?,?,?,?,?,?,?,?)""",
                         (event_id, team_id, discord_id, rsn, item, json.dumps(tile_ids), proof_url, link, now())).lastrowid


# Function: get_pick
# Purpose: The purpose of this function is to get a pick by its ID.
# Inputs: pick_id
# Outputs: The pick, or None
def get_pick(pick_id: int) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute("SELECT * FROM picks WHERE id=?", (pick_id,)).fetchone()


# Function: set_pick_message
# Purpose: The purpose of this function is to remember which message is asking about a pick.
# Inputs: pick_id, channel_id, message_id
# Outputs: None
def set_pick_message(pick_id: int, channel_id: int, message_id: int):
    with conn() as c:
        c.execute("UPDATE picks SET channel_id=?, message_id=? WHERE id=?", (channel_id, message_id, pick_id))


# Function: close_pick
# Purpose: The purpose of this function is to finish a pick so the same drop can't be used twice.
# Inputs: pick_id, status
# Outputs: True if it worked, False if it was already used
def close_pick(pick_id: int, status: str) -> bool:
    with conn() as c:
        return c.execute("UPDATE picks SET status=? WHERE id=? AND status='waiting'", (status, pick_id)).rowcount > 0


# Function: waiting_picks
# Purpose: The purpose of this function is to get the drops still waiting for a tile, oldest first.
# Inputs: event_id, team_id (None for every team)
# Outputs: List of picks
def waiting_picks(event_id: int, team_id: int | None = None) -> list[sqlite3.Row]:
    with conn() as c:
        return [r for r in c.execute("SELECT * FROM picks WHERE event_id=? AND status='waiting' ORDER BY id", (event_id,))
                if team_id in (None, r["team_id"])]


# ---------------------------------------------------------------- repeats
# Function: first_time
# Purpose: The purpose of this function is to check if something from Dink is new, and remember it if it is.
# Inputs: key, seconds (how long a repeat counts as the same thing)
# Outputs: True if it's new, False if it's a repeat
def first_time(key: str, seconds: int) -> bool:
    t = time.time()
    with conn() as c:
        c.execute("DELETE FROM seen WHERE at<?", (t - 2 * 86400,))
        return c.execute("INSERT INTO seen(key, at) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET at=excluded.at "
                         "WHERE seen.at<?", (key, t, t - seconds)).rowcount > 0


# Function: recent_drop
# Purpose: The purpose of this function is to find a drop Dink counted for someone in the last 2 hours, on a tile or
#   on another tile that wants the same item.
# Inputs: event_id, tile, discord_id
# Outputs: The progress entry, or None
def recent_drop(event_id: int, tile, discord_id: int) -> sqlite3.Row | None:
    since = datetime.fromtimestamp(time.time() - 7200, timezone.utc).isoformat(timespec="seconds")
    with conn() as c:
        rows = c.execute("""SELECT * FROM progress WHERE event_id=? AND discord_id=? AND via='dink' AND undone=0
                            AND at>=? ORDER BY id DESC""", (event_id, discord_id, since)).fetchall()
    return next((r for r in rows if r["tile_id"] == tile["id"]
                 or (tile["type"] in ("drop", "set") and matches(tile, r["item"] or ""))), None)


# Function: unix
# Purpose: The purpose of this function is to turn a saved time into the number Discord uses for timestamps.
# Inputs: text
# Outputs: Seconds since 1970
def unix(text: str) -> int:
    return int(datetime.fromisoformat(text).timestamp())
