# Banter Commands
# Josh White
# Last Edited: 12/27/2026
# Purpose: The /banter commands for adding jokes and changing what the bot comments on, plus the good morning message.
# Notes: Only the bot's owner can add, see or remove lines. Anybody can opt out of being joked about.

import logging
import os
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from services import banter
from services import bingo_db as db

log = logging.getLogger("oscbot.banter")
GUILD = discord.Object(id=int(os.getenv("GUILD_ID", "0") or 0))
KINDS = [app_commands.Choice(name="They get a drop", value="drop"), app_commands.Choice(name="They die", value="death")]


@app_commands.guilds(GUILD)
class Banter(commands.GroupCog, group_name="banter", group_description="What the bot says about people"):
    # Function: __init__
    # Purpose: The purpose of this function is to save the bot so the commands can use it.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # Function: cog_load
    # Purpose: The purpose of this function is to start checking for the good morning message.
    # Inputs: None
    # Outputs: None
    async def cog_load(self):
        self.morning.start()

    # Function: cog_unload
    # Purpose: The purpose of this function is to stop checking for the good morning message.
    # Inputs: None
    # Outputs: None
    async def cog_unload(self):
        self.morning.cancel()

    # Function: _need_owner
    # Purpose: The purpose of this function is to stop a command if the user isn't the bot's owner.
    # Inputs: i
    # Outputs: True or False
    async def _need_owner(self, i: discord.Interaction) -> bool:
        if await self.bot.is_owner(i.user):
            return True
        await i.response.send_message("Only the bot's owner can do that.", ephemeral=True)
        return False

    # Function: add
    # Purpose: The purpose of this function is to run /banter add, which gives the bot a new line to say.
    # Inputs: i, when, line, member, match, chance
    # Outputs: None
    @app_commands.command(name="add", description="(Owner) Add a line for the bot to say")
    @app_commands.describe(when="What sets it off", line="You can use {name} {item} {source} {value} and {count}",
                           member="Only for this person (blank = everybody)",
                           match="Only for this boss or item, like 'theatre of blood' (blank = anything)",
                           chance="How often it can come up, out of 100 (default 100)")
    @app_commands.choices(when=KINDS)
    async def add(self, i: discord.Interaction, when: app_commands.Choice[str], line: app_commands.Range[str, 1, 400],
                  member: discord.Member | None = None, match: str = "", chance: app_commands.Range[int, 1, 100] = 100):
        if not await self._need_owner(i):
            return
        lid = banter.add_line(when.value, line, member.id if member else None, match, chance)
        sample = banter.fill(line, name=member.display_name if member else i.user.display_name, item="Twisted bow",
                             source=match or "Zulrah", value="1.2B gp", count=3)
        await i.response.send_message(f"✅ Added line `{lid}`. It'll look like this:\n> {sample}", ephemeral=True)

    # Function: list_lines
    # Purpose: The purpose of this function is to run /banter list, which shows the lines you've added.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="list", description="(Owner) See the lines you've added")
    async def list_lines(self, i: discord.Interaction):
        if not await self._need_owner(i):
            return
        text = "\n".join(f"`{r['id']}` {r['kind']} · {'<@' + str(r['who']) + '>' if r['who'] else 'everybody'}"
                         f"{' · ' + r['match'] if r['match'] else ''} · {r['chance']}%: {r['line']}"
                         for r in banter.all_lines())
        await i.response.send_message(text[:2000] or "You haven't added any yet.", ephemeral=True,
                                      allowed_mentions=discord.AllowedMentions.none())

    # Function: remove
    # Purpose: The purpose of this function is to run /banter remove, which deletes a line.
    # Inputs: i, line_id
    # Outputs: None
    @app_commands.command(name="remove", description="(Owner) Delete a line (get the ID from /banter list)")
    async def remove(self, i: discord.Interaction, line_id: int):
        if not await self._need_owner(i):
            return
        ok = banter.remove_line(line_id)
        await i.response.send_message("🗑️ Gone." if ok else "No line with that ID.", ephemeral=True)

    # Function: settings
    # Purpose: The purpose of this function is to run /banter settings, which changes what the bot comments on.
    # Inputs: i, comments, announcer, deaths_channel, big_drop, morning_hour
    # Outputs: None
    @app_commands.command(name="settings", description="(Owner) Change what the bot comments on")
    @app_commands.describe(comments="Comments on drops and deaths", announcer="Leads, streaks and carries during a bingo",
                           deaths_channel="Where deaths get posted",
                           big_drop="How much gp a drop needs before everybody gets a comment (default 5,000,000)",
                           morning_hour="Hour for the good morning message, Eastern, 0-23. Use -1 to turn it off")
    async def settings(self, i: discord.Interaction, comments: bool | None = None, announcer: bool | None = None,
                       deaths_channel: discord.TextChannel | None = None,
                       big_drop: app_commands.Range[int, 0, 2_000_000_000] | None = None,
                       morning_hour: app_commands.Range[int, -1, 23] | None = None):
        if not await self._need_owner(i):
            return
        for key, val in (("comments", comments), ("announcer", announcer)):
            if val is not None:
                banter.set_setting(key, "on" if val else "off")
        for key, val in (("deaths_channel", deaths_channel.id if deaths_channel else None), ("big_drop", big_drop),
                         ("morning_hour", morning_hour)):
            if val is not None:
                banter.set_setting(key, val)
        ch, hour = banter.get_setting("deaths_channel"), int(banter.get_setting("morning_hour", "-1"))
        await i.response.send_message(
            f"Comments: **{banter.get_setting('comments', 'on')}** · Announcer: **{banter.get_setting('announcer', 'on')}**\n"
            f"Deaths: {f'<#{ch}>' if ch else '**not set**'} · Big drop: **{int(banter.get_setting('big_drop', '5000000')):,} gp**\n"
            f"Good morning: **{'off' if hour < 0 else f'{hour}:00 Eastern'}**", ephemeral=True)

    # Function: optout
    # Purpose: The purpose of this function is to run /banter optout, which lets anybody stop the jokes about them.
    # Inputs: i, stop
    # Outputs: None
    @app_commands.command(name="optout", description="Stop (or bring back) the bot's jokes about you")
    async def optout(self, i: discord.Interaction, stop: bool = True):
        banter.set_muted(i.user.id, stop)
        await i.response.send_message("Fair enough, I'll leave you alone. Your drops still count." if stop
                                      else "Welcome back. You asked for it.", ephemeral=True)

    # Function: morning
    # Purpose: The purpose of this function is to post the standings once a day at the hour that's set, during a bingo.
    # Inputs: None
    # Outputs: None
    @tasks.loop(minutes=5)
    async def morning(self):
        try:
            hour, ev = int(banter.get_setting("morning_hour", "-1")), db.current_event()
            if hour != datetime.now(banter.EASTERN).hour or not ev or ev["status"] != "active" \
                    or banter.get_setting("morning_last") == banter.today():
                return
            ch, bingo = self.bot.get_channel(ev["channel_id"]), self.bot.get_cog("Bingo")
            if ch and bingo:
                banter.set_setting("morning_last", banter.today())
                await ch.send("☀️ " + banter.morning_text(ev, bingo.team_rows(ev)))
        except Exception:   # a bad morning shouldn't stop the loop
            log.exception("Good morning message failed")

    # Function: before_morning
    # Purpose: The purpose of this function is to wait until the bot is online before the first check.
    # Inputs: None
    # Outputs: None
    @morning.before_loop
    async def before_morning(self):
        await self.bot.wait_until_ready()


# Function: setup
# Purpose: The purpose of this function is to set up the tables and add the banter commands to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    banter.init()
    await bot.add_cog(Banter(bot))
