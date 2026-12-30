# Website Data
# Josh White
# Last Edited: 12/30/2026
# Purpose: Puts together everything the website shows, straight from the bot's database.
# Notes: The site is public, so nothing in here should have Discord IDs, message links, notes or the password in it. People
#   show up by their RuneScape name.

import re

from services import board, shots, xp
from services import bingo_db as db

past: dict[int, dict] = {}   # finished bingos never change, so they only get worked out once


# Function: ms
# Purpose: The purpose of this function is to turn a saved time into the kind JavaScript uses.
# Inputs: text
# Outputs: Milliseconds since 1970, or 0 if there's no time
def ms(text: str | None) -> int:
    return db.unix(text) * 1000 if text else 0


# Function: name_of
# Purpose: The purpose of this function is to get somebody's RuneScape name.
# Inputs: uid
# Outputs: The name
def name_of(uid: int | None) -> str:
    names = db.rsns_for(uid) if uid else []
    return names[0] if names else "Somebody"


# Function: clean
# Purpose: The purpose of this function is to take the Discord stuff out of a message so it reads right on the website.
# Inputs: text
# Outputs: The cleaned up text
def clean(text: str) -> str:
    text = re.sub(r"<@!?(\d+)>", lambda m: name_of(int(m[1])), text)
    text = re.sub(r"<(?:#|@&|a?:\w+:|t:)[^>]*>", "", text)
    return re.sub(r"\*\*|__|`", "", text).strip()


# Function: color
# Purpose: The purpose of this function is to get a team's color, a little darker so white text shows up on it.
# Inputs: team, number (0 for the first team)
# Outputs: The color, like #b93d30
def color(team, number: int) -> str:
    return "#" + "".join(f"{int(v * 0.78):02x}" for v in board.rgb(team["color"], number))


# Function: newest
# Purpose: The purpose of this function is to get the newest announcer line or admin alert.
# Inputs: kind, since (only count ones from after this time)
# Outputs: The text, or None
def newest(kind: str, since: str | None = None) -> str | None:
    with db.conn() as c:
        r = c.execute("SELECT text FROM announcements WHERE kind=? AND active=1 AND at>=? ORDER BY id DESC LIMIT 1",
                      (kind, since or "")).fetchone()
    return clean(r["text"]) if r else None


# Function: tile_info
# Purpose: The purpose of this function is to put together one tile and how every team is doing on it.
# Inputs: t, n (how many tiles are on the board), teams (from live), when (when each team finished it)
# Outputs: Dictionary
def tile_info(t, n: int, teams: list[dict], when: dict) -> dict:
    return {"id": t["code"] or db.label(t, n), "name": t["name"], "type": t["type"], "need": t["qty"], "pts": t["points"],
            "from": [s.replace("*", "") for s in db.sources(t)], "items": db.patterns(t),
            "got": [min(tm["counts"].get(t["id"], 0), t["qty"]) for tm in teams],
            "state": [2 if t["id"] in tm["ok"] else 1 if t["id"] in tm["wait"] else 0 for tm in teams],
            "at": [when.get((tm["id"], t["id"]), 0) for tm in teams]}


# Function: finish_times
# Purpose: The purpose of this function is to work out when each team finished each tile.
# Inputs: rows (all the progress, oldest first), need (tile ID to amount)
# Outputs: Dictionary of (team ID, tile ID) to milliseconds
def finish_times(rows: list, need: dict[int, int]) -> dict:
    have, when = {}, {}
    for r in rows:
        k = (r["team_id"], r["tile_id"])
        have[k] = have.get(k, 0) + r["qty"]
        if k not in when and have[k] >= need.get(r["tile_id"], 10**12):
            when[k] = ms(r["at"])
    return when


# Function: live
# Purpose: The purpose of this function is to put together a bingo that's running, or one that just ended.
# Inputs: ev, rows (the standings from the Bingo cog), show_shots
# Outputs: Dictionary
def live(ev, rows: list[dict], show_shots: bool) -> dict:
    rows = sorted(rows, key=lambda r: r["order"])
    everything, n = db.all_tiles(ev["id"]), len(db.tiles(ev["id"]))
    with db.conn() as c:
        progress = c.execute("SELECT * FROM progress WHERE event_id=? AND undone=0 ORDER BY id", (ev["id"],)).fetchall()
    when = finish_times(progress, {t["id"]: t["qty"] for t in everything})
    kind = {t["id"]: t["type"] for t in everything}
    teams, players = [], []
    for k, r in enumerate(rows):
        t = r["team"]
        ok, wait = db.finished(ev, t["id"])
        members = {u: name_of(u) for u in db.members(t["id"])}
        teams.append({"id": t["id"], "counts": r["counts"], "ok": ok, "wait": wait, "public": {
            "name": t["name"], "color": color(t, r["order"]), "who": sorted(members.values(), key=str.lower),
            "pts": r["points"], "done": r["done"], "waiting": len(wait), "extras": r["extras"], "lineBonus": r["bonus"]}})
        share = db.contributions(ev["id"], t["id"])
        for u, who in members.items():
            players.append({"name": who, "team": k, "pts": round(share.get(u, 0), 1), "drops": sum(
                1 for p in progress if p["team_id"] == t["id"] and p["discord_id"] == u and p["via"] not in ("xp", "admin")
                and kind.get(p["tile_id"]) in ("drop", "set", "manual"))})
    label = {t["id"]: t["code"] or db.label(t, n) for t in everything}
    bonus = {t["id"] for t in everything if t["bonus"]}
    spot = {tm["id"]: k for k, tm in enumerate(teams)}
    saved = shots.files() if show_shots else {}
    drops = [{"at": ms(p["at"]), "team": spot[p["team_id"]], "who": p["rsn"] or name_of(p["discord_id"]),
              "item": p["item"] if p["via"] == "dink" else None, "tile": label[p["tile_id"]], "bonus": p["tile_id"] in bonus,
              "ok": p["tile_id"] not in teams[spot[p["team_id"]]]["wait"],
              **({"shot": saved[p["link"]]} if p["link"] in saved else {})}
             for p in reversed(progress) if p["team_id"] in spot and kind.get(p["tile_id"]) in ("drop", "set", "manual")
             and p["via"] != "admin"]
    skills = sorted({s for t in everything if t["type"] == "xp" for s in db.patterns(t)})
    gains = [{"name": rsn, "team": k, "xp": {s: g.get(s, 0) for s in skills}} for k, tm in enumerate(teams) if skills
             for u in db.members(tm["id"]) for rsn in db.rsns_for(u) for g in [xp.gained(ev["id"], rsn)]]
    info = [tile_info(t, n, teams, when) for t in everything]
    return {"name": ev["name"], "status": ev["status"], "started": ms(ev["started_at"]), "ended": ms(ev["ended_at"]),
            "lineBonus": ev["line_points"], "lockout": bool(ev["lockout"]), "cols": db.grid(n)[0],
            "teams": [tm["public"] for tm in teams], "tiles": info[:n], "extras": info[n:], "drops": drops, "players": players,
            "skills": skills, "xp": gains, "say": newest("announcer", ev["started_at"])}


# Function: finished_bingo
# Purpose: The purpose of this function is to put together a past bingo for the history page.
# Inputs: ev, rows (the final standings from the Bingo cog)
# Outputs: Dictionary
def finished_bingo(ev, rows: list[dict]) -> dict:
    if ev["id"] not in past:
        past[ev["id"]] = {"name": ev["name"], "ended": ms(ev["ended_at"]), "teams": [
            {"name": r["name"], "color": color(r["team"], r["order"]), "pts": r["points"], "done": r["done"],
             "who": sorted((name_of(u) for u in db.members(r["team"]["id"])), key=str.lower)} for r in rows]}
    return past[ev["id"]]


# Function: build
# Purpose: The purpose of this function is to put together everything the website needs.
# Inputs: standings (the Bingo cog's team_rows), show_shots
# Outputs: Dictionary
def build(standings, show_shots: bool = False) -> dict:
    ev = db.current_event()
    with db.conn() as c:   # only ones that really ran
        old = c.execute("SELECT * FROM events WHERE status='ended' AND started_at IS NOT NULL ORDER BY id DESC").fetchall()
    return {"bingo": live(ev, standings(ev), show_shots) if ev and ev["status"] in db.LIVE else None,
            "soon": ev["name"] if ev and ev["status"] == "setup" else None, "alert": newest("alert"),
            "history": [finished_bingo(e, standings(e)) for e in old]}
