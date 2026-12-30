# Google Sheet Sync
# Josh White
# Last Edited: 12/30/2026
# Purpose: Checks the boxes on the bingo's Google Sheet when a drop counts or an admin approves a tile.
# Notes: Only goes one way, from the bot to the sheet. Each team needs a tab called "<team name> Tiles" or
#   "Team 1 Tiles", with the tile in column A, how many it needs in E, a box for each drop from F to M and the admin box
#   in N. It finds rows by the tile, only writes to cells that are already checkboxes, and leaves a row alone until
#   something on that tile changes.

import asyncio
import logging
import os

import discord
from discord import app_commands
from discord.ext import commands, tasks

from services import bingo_db as db
from services import sheets
from services.perms import is_admin

log = logging.getLogger("oscbot.sheet")
GUILD = discord.Object(id=int(os.getenv("GUILD_ID", "0") or 0))
MOST = 8   # boxes from F to M


# Function: wanted
# Purpose: The purpose of this function is to work out which boxes should be checked for a team.
# Inputs: ev, team_id
# Outputs: Dictionary of tile ID to (tile, boxes like "110|0", with the admin box after the line)
def wanted(ev, team_id: int) -> dict:
    counts, done = db.team_counts(ev["id"], team_id), db.finished(ev, team_id)[0]
    out = {}
    for t in db.all_tiles(ev["id"]):
        if t["type"] not in ("drop", "set", "manual") or t["qty"] > MOST:   # nothing to check off for kills and XP
            continue
        if t["type"] == "set":   # each item has its own box
            left = db.parts_left(ev["id"], team_id, t) if counts.get(t["id"]) else db.patterns(t)
            boxes = "".join("0" if p in left else "1" for p in db.patterns(t))
        else:
            got = min(counts.get(t["id"], 0), t["qty"])
            boxes = "1" * got + "0" * (t["qty"] - got)
        out[t["id"]] = (t, f"{boxes}|{int(t['id'] in done)}")
    return out


# Function: saved
# Purpose: The purpose of this function is to get what the bot last put on the sheet for a team.
# Inputs: event_id, team_id
# Outputs: Dictionary of tile ID to boxes
def saved(event_id: int, team_id: int) -> dict[int, str]:
    with db.conn() as c:
        return {r["tile_id"]: r["boxes"] for r in c.execute(
            "SELECT tile_id, boxes FROM sheet_boxes WHERE event_id=? AND team_id=?", (event_id, team_id))}


# Function: changes
# Purpose: The purpose of this function is to find the tiles that changed since the last time the sheet was updated.
# Inputs: ev, team_id
# Outputs: Dictionary of tile ID to (tile, boxes)
def changes(ev, team_id: int) -> dict:
    old = saved(ev["id"], team_id)
    return {i: (t, b) for i, (t, b) in wanted(ev, team_id).items() if b != old.get(i, "0" * t["qty"] + "|0")}


# Function: tab_for
# Purpose: The purpose of this function is to find a team's tab.
# Inputs: team, number (1 for the first team), names (every tab in the sheet)
# Outputs: The tab's name, or None
def tab_for(team, number: int, names: list[str]) -> str | None:
    return next((n for want in (f"{team['name']} Tiles", f"Team {number} Tiles") for n in names
                 if n.strip().lower() == want.lower()), None)


# Function: rows_of
# Purpose: The purpose of this function is to find which row each tile is on. Bonuses go under the board, so if something
#   like P10 is on there twice, the first is the board tile and the last is the bonus.
# Inputs: values (columns A to N)
# Outputs: Dictionary of tile name, like H3 or Bonus P10, to (row number, the row)
def rows_of(values: list[list]) -> dict:
    out = {}
    for n, r in enumerate(values, start=1):
        name = str(r[0]).strip().upper() if r else ""
        if name:
            row = (n, r + [""] * (14 - len(r)))
            out.setdefault(name, row)
            out[f"Bonus {name}"] = row
    return out


# Function: row_problem
# Purpose: The purpose of this function is to check that a tile's row looks right before writing to it.
# Inputs: name, tile, rows (from rows_of)
# Outputs: What's wrong, or None if it's fine
def row_problem(name: str, tile, rows: dict) -> str | None:
    if name not in rows:
        return f"{name} isn't on the sheet"
    row = rows[name][1]
    if row[4] != tile["qty"]:
        return f"{name} needs {tile['qty']} on the bot but {row[4]} on the sheet"
    if not all(isinstance(v, bool) for v in row[5:5 + tile["qty"]] + [row[13]]):
        return f"{name} is missing a checkbox"
    return None


class Sheet(commands.GroupCog, group_name="sheet", group_description="Google Sheet for the bingo"):
    # Function: __init__
    # Purpose: The purpose of this function is to save the bot and set up the lock.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.problems: list[str] = []

    # Function: cog_load
    # Purpose: The purpose of this function is to start the loop that runs every minute.
    # Inputs: None
    # Outputs: None
    async def cog_load(self):
        self.loop.start()

    # Function: cog_unload
    # Purpose: The purpose of this function is to stop the loop.
    # Inputs: None
    # Outputs: None
    async def cog_unload(self):
        self.loop.cancel()

    # Function: sync
    # Purpose: The purpose of this function is to check or clear the boxes for every tile that changed.
    # Inputs: ev
    # Outputs: How many tiles were updated
    async def sync(self, ev) -> int:
        async with self.lock:
            teams = db.teams(ev["id"])
            todo = [(k, t, c) for k, t in enumerate(teams, start=1) if (c := changes(ev, t["id"]))]
            if not todo:
                return 0
            names, n = await asyncio.to_thread(sheets.tabs, ev["sheet_id"]), len(db.tiles(ev["id"]))
            cells, done, self.problems = {}, [], []
            for number, team, changed in todo:
                tab = tab_for(team, number, names)
                if not tab:
                    self.problems.append(f"No tab for {team['name']}")
                    continue
                quoted = "'" + tab.replace("'", "''") + "'"
                rows = rows_of((await asyncio.to_thread(sheets.read, ev["sheet_id"], [f"{quoted}!A1:N1000"]))[0])
                for tile_id, (t, boxes) in changed.items():
                    name = db.label(t, n)
                    if problem := row_problem(name, t, rows):
                        self.problems.append(f"{tab}: {problem}")
                        continue
                    row, (drops, admin) = rows[name][0], boxes.split("|")
                    cells[f"{quoted}!F{row}:{chr(ord('E') + t['qty'])}{row}"] = [b == "1" for b in drops]
                    cells[f"{quoted}!N{row}"] = [admin == "1"]
                    done.append((ev["id"], team["id"], tile_id, boxes))
            if cells:
                await asyncio.to_thread(sheets.write, ev["sheet_id"], cells)
                with db.conn() as c:
                    c.executemany("INSERT OR REPLACE INTO sheet_boxes(event_id,team_id,tile_id,boxes) VALUES (?,?,?,?)", done)
            for p in self.problems:
                log.warning("Sheet: %s", p)
            return len(done)

    # Function: loop
    # Purpose: The purpose of this function is to update the sheet once a minute if anything changed. If Google doesn't
    #   answer, it tries again the next minute.
    # Inputs: None
    # Outputs: None
    @tasks.loop(minutes=1)
    async def loop(self):
        ev = db.last_event()
        if not ev or not ev["sheet_id"] or ev["status"] == "setup":
            return
        try:
            await self.sync(ev)
        except Exception as e:   # one bad try shouldn't stop the loop
            self.problems = [f"Google said no: {e}"[:300]]
            log.warning("Sheet update failed: %s", e)

    # Function: before_loop
    # Purpose: The purpose of this function is to wait until the bot is online before the first update.
    # Inputs: None
    # Outputs: None
    @loop.before_loop
    async def before_loop(self):
        await self.bot.wait_until_ready()

    # Function: link
    # Purpose: The purpose of this function is to run /sheet link, which checks a Google Sheet against the board and
    #   starts updating it. It doesn't write anything by itself.
    # Inputs: i, url
    # Outputs: None
    @app_commands.command(name="link", description="(Admin) Check off drops on a Google Sheet by itself")
    @app_commands.describe(url="The link to the sheet")
    async def link(self, i: discord.Interaction, url: str):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        ev, sid, email = db.current_event(), sheets.sheet_id(url), sheets.email()
        if not ev or not db.teams(ev["id"]) or not db.tiles(ev["id"]):
            return await i.response.send_message("Set up the bingo's teams and tiles first.", ephemeral=True)
        if not sid:
            return await i.response.send_message("That isn't a Google Sheets link.", ephemeral=True)
        if not email:
            return await i.response.send_message("There's no Google key on the bot yet. Put it at data/google_key.json.",
                                                 ephemeral=True)
        await i.response.defer(ephemeral=True)
        try:
            names, problems = await asyncio.to_thread(sheets.tabs, sid), []
            for number, team in enumerate(db.teams(ev["id"]), start=1):
                tab = tab_for(team, number, names)
                if not tab:
                    problems.append(f"No tab called {team['name']} Tiles or Team {number} Tiles")
                    continue
                quoted = "'" + tab.replace("'", "''") + "'"
                rows, n = rows_of((await asyncio.to_thread(sheets.read, sid, [f"{quoted}!A1:N1000"]))[0]), len(db.tiles(ev["id"]))
                problems += [f"{tab}: {p}" for t, _ in wanted(ev, team["id"]).values()
                             if (p := row_problem(db.label(t, n), t, rows))]
        except Exception as e:
            log.warning("Couldn't open the sheet: %s", e)
            return await i.followup.send(f"I couldn't open that sheet. Share it with `{email}` as an editor and try again.")
        if problems:
            more = f"\n...and {len(problems) - 15} more" if len(problems) > 15 else ""
            return await i.followup.send("The sheet doesn't match the board, so I didn't link it:\n"
                                         + "\n".join(f"❌ {p}" for p in problems[:15]) + more)
        with db.conn() as c:
            c.execute("DELETE FROM sheet_boxes WHERE event_id=?", (ev["id"],))
        db.set_event(ev["id"], sheet_id=sid)
        await i.followup.send(f"✅ Linked. Every tile matches. Make sure it's shared with `{email}` as an editor, not a viewer. "
                              "Boxes get checked within a minute of a drop.")

    # Function: status
    # Purpose: The purpose of this function is to run /sheet status, which updates the sheet now and shows any problems.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="status", description="(Admin) Update the sheet now and see if anything's wrong")
    async def status(self, i: discord.Interaction):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        ev = db.last_event()
        if not ev or not ev["sheet_id"]:
            return await i.response.send_message("No sheet is linked.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        try:
            n = await self.sync(ev)
        except Exception as e:
            return await i.followup.send(f"❌ Google said no: {e}"[:1900])
        await i.followup.send(f"✅ {n} tile(s) updated." + "".join(f"\n❌ {p}" for p in self.problems[:15]))

    # Function: unlink
    # Purpose: The purpose of this function is to run /sheet unlink, which stops updating the sheet.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="unlink", description="(Admin) Stop updating the sheet")
    async def unlink(self, i: discord.Interaction):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        ev = db.last_event()
        if ev:
            db.set_event(ev["id"], sheet_id=None)
        await i.response.send_message("The bot won't touch the sheet anymore.", ephemeral=True)


# Function: setup
# Purpose: The purpose of this function is to add the sheet updates to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    db.init()
    await bot.add_cog(Sheet(bot), guild=GUILD)
