# XP Tiles
# Josh White
# Last Edited: 12/27/2026
# Purpose: Checks everybody's XP while a bingo is running and adds it to their team's XP tiles.
# Notes: Everybody on the team adds to the same goal. It only does anything if the board has XP tiles.

import asyncio
import logging
import time

import aiohttp
from discord.ext import commands, tasks

from services import bingo_db as db
from services import xp

log = logging.getLogger("oscbot.xp")
CHECK_EVERY = 20 * 60   # seconds between looking everybody up on the hiscores
AT_ONCE = 3             # how many players to look up at the same time


# Function: xp_tiles
# Purpose: The purpose of this function is to get the XP tiles in a bingo.
# Inputs: ev
# Outputs: List of tiles
def xp_tiles(ev) -> list:
    return [t for t in db.tiles(ev["id"]) if t["type"] == "xp"]


# Function: players
# Purpose: The purpose of this function is to list every linked name that's on a team.
# Inputs: ev
# Outputs: List of (team ID, Discord user ID, name)
def players(ev) -> list[tuple[int, int, str]]:
    return [(t["id"], u, rsn) for t in db.teams(ev["id"]) for u in db.members(t["id"]) for rsn in db.rsns_for(u)]


class Xp(commands.Cog):
    # Function: __init__
    # Purpose: The purpose of this function is to save the bot and set up the locks.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.counting = asyncio.Lock()
        self.looking = asyncio.Lock()
        self.last_check = 0.0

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

    # Function: look_up
    # Purpose: The purpose of this function is to look players up on the hiscores and save their XP. The first time it
    #   works for somebody, that's their starting XP.
    # Inputs: ev, names
    # Outputs: Names it couldn't look up
    async def look_up(self, ev, names: list[str]) -> list[str]:
        failed, gate = [], asyncio.Semaphore(AT_ONCE)

        # Function: one
        # Purpose: The purpose of this function is to look up one player.
        # Inputs: session, rsn
        # Outputs: None
        async def one(session, rsn):
            async with gate:
                got = await xp.fetch(session, rsn)
                await asyncio.sleep(0.3)   # go easy on the hiscores
            if got is None:
                failed.append(rsn)
                return
            xp.save(rsn, got)
            if not xp.is_ready(ev["id"], rsn):
                xp.set_start(ev["id"], rsn)

        async with self.looking, aiohttp.ClientSession(headers={"User-Agent": "OSCBot clan bingo"}) as session:
            await asyncio.gather(*(one(session, n) for n in names))
        return failed

    # Function: check
    # Purpose: The purpose of this function is to look everybody up and add what they gained to the tiles.
    # Inputs: ev
    # Outputs: Names it couldn't look up
    async def check(self, ev) -> list[str]:
        self.last_check = time.time()
        failed = await self.look_up(ev, [rsn for _, _, rsn in players(ev)])
        await self.count(ev)
        return failed

    # Function: count
    # Purpose: The purpose of this function is to add any new XP to each team's XP tiles. A tile stops counting for a
    #   team once they finish it, or for everybody else once it's claimed in a lockout.
    # Inputs: ev
    # Outputs: None
    async def count(self, ev):
        async with self.counting:
            bingo, tiles = self.bot.get_cog("Bingo"), xp_tiles(ev)
            for team_id, uid, rsn in players(ev) if tiles else []:
                gained = xp.gained(ev["id"], rsn)
                for t in tiles:
                    new = sum(v for k, v in gained.items() if db.matches(t, k)) - xp.counted(t["id"], rsn)
                    if new <= 0 or db.team_counts(ev["id"], team_id).get(t["id"], 0) >= t["qty"]:
                        continue
                    if ev["lockout"] and t["id"] in db.first_finishers(ev["id"]):
                        continue
                    await bingo.record(ev, team_id, t, uid, db.key(rsn), "XP", new, "xp")

    # Function: loop
    # Purpose: The purpose of this function is to run once a minute. It counts XP Dink sent in, gets the starting XP of
    #   anybody new, and checks the hiscores when it's time.
    # Inputs: None
    # Outputs: None
    @tasks.loop(minutes=1)
    async def loop(self):
        try:
            ev = db.current_event()
            if not ev or ev["status"] != "active" or not xp_tiles(ev) or self.looking.locked():
                return
            if time.time() - self.last_check >= CHECK_EVERY:
                await self.check(ev)
                return
            new = [rsn for _, _, rsn in players(ev) if not xp.is_ready(ev["id"], rsn)]
            if new:
                await self.look_up(ev, new)
            await self.count(ev)
        except Exception:   # one bad check shouldn't stop the loop
            log.exception("XP check failed")

    # Function: before_loop
    # Purpose: The purpose of this function is to wait until the bot is online before the first check.
    # Inputs: None
    # Outputs: None
    @loop.before_loop
    async def before_loop(self):
        await self.bot.wait_until_ready()


# Function: setup
# Purpose: The purpose of this function is to add the XP tracking to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    db.init()
    await bot.add_cog(Xp(bot))
