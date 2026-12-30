# What Can I Do
# Josh White
# Last Edited: 12/30/2026
# Purpose: The /whatcanido command. Tells somebody what their team is closest to finishing and which bosses still have the
#   most on the board.
# Notes: Tiles waiting on an admin count as finished here, so nobody goes after something their team already has.

import os
import string

import discord
from discord import app_commands
from discord.ext import commands

from services import bingo_db as db
from services import board
from services.xp import short

GUILD = discord.Object(id=int(os.getenv("GUILD_ID", "0") or 0))
SHOW = 5         # how many of each thing to show
CLOSE = 5        # a row or column shows up when it needs this many tiles or less
LONGEST = 1900   # Discord cuts messages off at 2000


# Function: boss
# Purpose: The purpose of this function is to write out where a tile's drop comes from.
# Inputs: t
# Outputs: The name, like "Callisto / Artio", or empty text if it can be from anywhere
def boss(t) -> str:
    name = " / ".join(string.capwords(s.replace("*", "")) for s in db.sources(t)[:2])
    return name.replace(" Of ", " of ").replace(" The ", " the ")


# Function: still_open
# Purpose: The purpose of this function is to get the tiles a team still needs something for.
# Inputs: ev, team_id
# Outputs: List of tiles, and dictionary of tile ID to how much they have
def still_open(ev, team_id: int) -> tuple[list, dict[int, int]]:
    everything = db.all_tiles(ev["id"])
    return db.open_tiles(ev["id"], team_id, {t["id"] for t in everything}), db.team_counts(ev["id"], team_id)


# Function: line
# Purpose: The purpose of this function is to write out one tile and how far along it is.
# Inputs: t, counts, n (how many tiles are on the board), where (True adds the boss)
# Outputs: One line of text
def line(t, counts: dict[int, int], n: int, where: bool = True) -> str:
    have = f" · {short(counts.get(t['id'], 0))}/{short(t['qty'])}" if t["qty"] > 1 else ""
    source = f" · {boss(t)}" if where and boss(t) else ""
    return f"**{db.label(t, n)}** {t['name']}{have}{source} · {t['points']} pt"


# Function: ideas
# Purpose: The purpose of this function is to pick what a team should go for: tiles they already started, rows and columns
#   that are almost full, and the bosses with the most points left.
# Inputs: ev, team_id
# Outputs: List of (title, text)
def ideas(ev, team_id: int) -> list[tuple[str, str]]:
    left, counts = still_open(ev, team_id)
    tiles = db.tiles(ev["id"])
    n, out = len(tiles), []
    started = sorted((t for t in left if counts.get(t["id"])), key=lambda t: (-counts[t["id"]] / t["qty"], -t["points"]))
    if started:
        out.append(("Already started", "\n".join(line(t, counts, n) for t in started[:SHOW])))
    if ev["line_points"]:
        need = {t["pos"]: t for t in left if not t["bonus"]}
        full = {t["pos"] for t in tiles}
        close = []
        for name, spots in board.all_lines(n).items():
            missing = [need[p] for p in spots if p in need]
            if 0 < len(missing) <= CLOSE and all(p in full for p in spots):
                close.append((len(missing), name, missing))
        close.sort(key=lambda c: c[0])
        if close:
            out.append((f"Almost a full row or column (+{ev['line_points']})", "\n".join(
                f"**{name[0].upper() + name[1:]}** needs " + ", ".join(f"{db.label(t, n)} {t['name']}" for t in missing)
                for _, name, missing in close[:3])))
    bosses: dict[str, list] = {}
    for t in left:
        if boss(t):
            bosses.setdefault(boss(t), []).append(t)
    best = sorted(bosses.items(), key=lambda b: (-sum(t["points"] for t in b[1]), b[0]))
    if best:
        out.append(("Bosses with the most left", "\n".join(
            f"**{name}**: {len(ts)} tile{'s' if len(ts) > 1 else ''}, {sum(t['points'] for t in ts)} pts"
            for name, ts in best[:SHOW])))
    return out


class WhatCanIDo(commands.Cog):
    # Function: boss_autocomplete
    # Purpose: The purpose of this function is to suggest bosses your team still needs something from.
    # Inputs: i, current
    # Outputs: List of up to 25 choices
    async def boss_autocomplete(self, i: discord.Interaction, current: str):
        ev = db.current_event()
        team = db.team_for(ev["id"], i.user.id) if ev else None
        names = sorted({boss(t) for t in still_open(ev, team["id"])[0]} - {""}) if team else []
        return [app_commands.Choice(name=n[:100], value=n[:100]) for n in names if current.lower() in n.lower()][:25]

    # Function: whatcanido
    # Purpose: The purpose of this function is to run /whatcanido, which shows what your team should go for, or what's left
    #   from one boss.
    # Inputs: i, boss_name
    # Outputs: None
    @app_commands.command(name="whatcanido", description="See what your team is closest to and what's worth doing")
    @app_commands.guilds(GUILD)
    @app_commands.rename(boss_name="boss")
    @app_commands.describe(boss_name="See everything you still need from one boss")
    @app_commands.autocomplete(boss_name=boss_autocomplete)
    async def whatcanido(self, i: discord.Interaction, boss_name: str = ""):
        ev = db.current_event()
        team = db.team_for(ev["id"], i.user.id) if ev else None
        if not team or ev["status"] == "checking":
            return await i.response.send_message("The bingo is over, the admins are just checking things." if team
                                                 else "You're not on a bingo team right now.", ephemeral=True)
        e = discord.Embed(title=f"What {team['name']} can do"[:256], color=0xF1C40F)
        if boss_name:
            left, counts = still_open(ev, team["id"])
            found = [t for t in left if boss_name.strip().lower() in boss(t).lower()]
            if not found:
                return await i.response.send_message(f"Your team doesn't need anything from {boss_name[:100]}.", ephemeral=True)
            n, text = len(db.tiles(ev["id"])), ""
            for shown, t in enumerate(found):
                row = line(t, counts, n, where=False) + "\n"
                if len(text + row) > LONGEST:
                    text += f"...and {len(found) - shown} more"
                    break
                text += row
            e.title, e.description = f"Still needed from {boss_name}"[:256], text
        else:
            for title, text in ideas(ev, team["id"]):
                e.add_field(name=title, value=text[:1024], inline=False)
            if not e.fields:
                e.description = "Your team has everything. Go touch grass."
            e.set_footer(text="Pick a boss to see everything you still need from it")
        await i.response.send_message(embed=e, ephemeral=True)


# Function: setup
# Purpose: The purpose of this function is to add /whatcanido to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    db.init()
    await bot.add_cog(WhatCanIDo(bot))
