# Ranks Database
# Josh White
# Last Edited: 12/27/2026
# Purpose: Remembers everybody's clan ranks and onboarding info, in the same SQLite file as bingo.
# Notes: Ranks are saved by name, not by role ID, so they carry over to a different Discord server. Nothing in here
#   takes a rank away unless an admin does it on purpose.

import json

from ranks_config import PVM_ORDER, is_pvm
from services import bingo_db as db

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    discord_id INTEGER PRIMARY KEY, name TEXT, alias TEXT, rsn TEXT, recruited_by TEXT, joined TEXT,
    ranks TEXT NOT NULL DEFAULT '[]', updated_at TEXT);
CREATE TABLE IF NOT EXISTS rank_log (
    id INTEGER PRIMARY KEY, discord_id INTEGER NOT NULL, before TEXT, after TEXT, why TEXT, at TEXT NOT NULL);
"""


# Function: init
# Purpose: The purpose of this function is to create the rank tables if they aren't there yet.
# Inputs: None
# Outputs: None
def init():
    with db.conn() as c:
        c.executescript(SCHEMA)


# Function: get_ranks
# Purpose: The purpose of this function is to get the ranks saved for someone.
# Inputs: discord_id
# Outputs: List of rank names
def get_ranks(discord_id: int) -> list[str]:
    with db.conn() as c:
        r = c.execute("SELECT ranks FROM players WHERE discord_id=?", (discord_id,)).fetchone()
    return json.loads(r["ranks"]) if r else []


# Function: everybody
# Purpose: The purpose of this function is to get everybody who has a rank saved.
# Inputs: None
# Outputs: Dictionary of Discord user ID to list of rank names
def everybody() -> dict[int, list[str]]:
    with db.conn() as c:
        rows = c.execute("SELECT discord_id, ranks FROM players WHERE ranks!='[]'").fetchall()
    return {r["discord_id"]: json.loads(r["ranks"]) for r in rows}


# Function: save_ranks
# Purpose: The purpose of this function is to save someone's ranks and keep a log of the change.
# Inputs: discord_id, name, ranks, why
# Outputs: True if something changed, False if not
def save_ranks(discord_id: int, name: str, ranks: list[str], why: str) -> bool:
    old = get_ranks(discord_id)
    if sorted(old) == sorted(ranks):
        return False
    with db.conn() as c:
        c.execute("""INSERT INTO players(discord_id, name, ranks, updated_at) VALUES (?,?,?,?)
                     ON CONFLICT(discord_id) DO UPDATE SET name=excluded.name, ranks=excluded.ranks,
                     updated_at=excluded.updated_at""", (discord_id, name, json.dumps(ranks), db.now()))
        c.execute("INSERT INTO rank_log(discord_id, before, after, why, at) VALUES (?,?,?,?,?)",
                  (discord_id, json.dumps(old), json.dumps(ranks), why, db.now()))
    return True


# Function: merge
# Purpose: The purpose of this function is to combine the ranks someone has on Discord with the saved ones. A PVM rank
#   on Discord replaces the saved one. A rank that's missing on Discord is kept, never erased.
# Inputs: saved, seen
# Outputs: List of rank names
def merge(saved: list[str], seen: list[str]) -> list[str]:
    pvm = [r for r in seen if is_pvm(r)] or [r for r in saved if is_pvm(r)]
    top = [max(pvm, key=PVM_ORDER.index)] if pvm else []
    social = [r for r in saved if not is_pvm(r)]
    return top + social + [r for r in seen if not is_pvm(r) and r not in social]


# Function: with_rank
# Purpose: The purpose of this function is to add a new rank. PVM ranks replace each other, the rest are kept.
# Inputs: ranks, new
# Outputs: List of rank names
def with_rank(ranks: list[str], new: str) -> list[str]:
    keep = [r for r in ranks if r != new and not (is_pvm(new) and is_pvm(r))]
    return [new] + keep


# Function: save_onboarding
# Purpose: The purpose of this function is to save what someone wrote in the onboarding channel. It never touches ranks.
# Inputs: data
# Outputs: None
def save_onboarding(data: dict):
    with db.conn() as c:
        c.execute("""INSERT INTO players(discord_id, name, alias, rsn, recruited_by, joined, updated_at)
                     VALUES (:discord_id, :name, :alias, :rsn, :recruited_by, :joined, :at)
                     ON CONFLICT(discord_id) DO UPDATE SET name=excluded.name, alias=excluded.alias, rsn=excluded.rsn,
                     recruited_by=excluded.recruited_by, joined=excluded.joined""", {**data, "at": db.now()})
