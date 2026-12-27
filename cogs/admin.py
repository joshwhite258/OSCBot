# Admin Commands
# Josh White
# Last Edited: 12/27/2026
# Purpose: The /oscbot commands: update pulls the newest code from GitHub and restarts, cleanup deletes the bot's
#   old messages, alert posts a message for everybody, and say lets the owner talk through the bot.
# Notes: Update only works when the bot runs as a systemd service from a git clone.

import asyncio
import json
import logging
import os
import sys

import discord
from discord import app_commands
from discord.ext import commands

from services import banter
from services import bingo_db as db
from services.perms import is_admin


log = logging.getLogger("oscbot.admin")

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE = os.getenv("OSCBOT_SERVICE", "oscbot")
MARKER = os.path.join(REPO_DIR, "data", "pending_update.json")
NOTICE_SECONDS = 60   # update / back-online notices delete themselves after this long

# /oscbot cleanup keeps these unless everything=True (matched on the start of an embed title).
KEEP_TITLES = ("🏆 ", "🎉 ", "🎯 Bingo")   # bingo results / tile completions stay


# Function: is_report
# Purpose: The purpose of this function is to check if a message is a bingo result that cleanup should keep.
# Inputs: m
# Outputs: True or False
def is_report(m: discord.Message) -> bool:
    for e in m.embeds:
        t = (e.title or "").strip()
        if t.startswith(KEEP_TITLES):
            return True
    return False

_GUILDS = [discord.Object(id=int(os.getenv("GUILD_ID", "0")))]


# Function: run
# Purpose: The purpose of this function is to run a terminal command in the repo folder.
# Inputs: timeout
# Outputs: The exit code and the command's output
async def run(*args: str, timeout: int = 300) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=REPO_DIR,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, f"timed out after {timeout}s"
    return proc.returncode, out.decode(errors="replace").strip()


# Function: clip
# Purpose: The purpose of this function is to shorten long text so it fits in a Discord message, keeping the
#   end.
# Inputs: text, limit
# Outputs: The shortened text
def clip(text: str, limit: int = 1500) -> str:
    return text if len(text) <= limit else "…" + text[-limit:]


@app_commands.guilds(*_GUILDS)
class Admin(commands.GroupCog, group_name="oscbot", group_description="Manage OSCBot itself"):
    # Function: __init__
    # Purpose: The purpose of this function is to save the bot so the commands can use it.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # Function: update
    # Purpose: The purpose of this function is to run /oscbot update, which pulls the newest code and restarts
    #   the bot.
    # Inputs: interaction
    # Outputs: None
    @app_commands.command(name="update", description="Pull the latest OSCBot code from GitHub and restart")
    async def update(self, interaction: discord.Interaction):
        if not (is_admin(interaction.user) or await self.bot.is_owner(interaction.user)):
            await interaction.response.send_message("Admins only.", ephemeral=True)
            return
        await interaction.response.defer(thinking=True)

        _, old = await run("git", "rev-parse", "--short", "HEAD")
        code, out = await run("git", "pull", "--ff-only")
        if code != 0:
            await interaction.followup.send(f"❌ `git pull` failed, nothing changed:\n```\n{clip(out)}\n```")
            return
        _, new = await run("git", "rev-parse", "--short", "HEAD")

        if old == new:
            msg = await interaction.followup.send(f"✅ Already up to date (`{new}`). No restart needed.", wait=True)
            await msg.delete(delay=NOTICE_SECONDS)
            return

        _, log_lines = await run("git", "log", "--oneline", "--no-decorate", f"{old}..{new}")
        _, changed = await run("git", "diff", "--name-only", old, new)

        if "requirements.txt" in changed.split():
            code, out = await run(sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt", timeout=600)
            if code != 0:
                await interaction.followup.send(
                    f"⚠️ Pulled `{old}` → `{new}` but `pip install` failed, so I did NOT restart:\n```\n{clip(out)}\n```"
                )
                return

        msg = await interaction.followup.send(
            f"⬇️ Updated `{old}` → `{new}`:\n```\n{clip(log_lines, 1200)}\n```\nRestarting…", wait=True
        )
        # Leave a note so the new process can say it's back (and tidy up this message).
        os.makedirs(os.path.dirname(MARKER), exist_ok=True)
        with open(MARKER, "w") as f:
            json.dump({"channel_id": interaction.channel_id, "message_id": msg.id, "old": old, "new": new}, f)

        # --no-block: queue the restart and return, so systemd restarts us after this reply is sent.
        code, out = await run("systemctl", "--no-block", "restart", SERVICE, timeout=30)
        if code != 0:
            os.remove(MARKER)
            await interaction.followup.send(
                f"❌ Code is updated but the restart failed. Restart it by hand "
                f"(`systemctl restart {SERVICE}`):\n```\n{clip(out)}\n```"
            )

    # Function: cleanup
    # Purpose: The purpose of this function is to run /oscbot cleanup, which deletes the bot's old messages in a
    #   channel.
    # Inputs: interaction, everything, scan
    # Outputs: None
    @app_commands.command(name="cleanup", description="Delete OSCBot's messages here (keeps bingo results)")
    @app_commands.describe(
        everything="Also delete bingo results (default: keep them)",
        scan="How many recent messages to look through (default 500)",
    )
    async def cleanup(self, interaction: discord.Interaction, everything: bool = False,
                      scan: app_commands.Range[int, 10, 5000] = 500):
        if not (is_admin(interaction.user) or await self.bot.is_owner(interaction.user)):
            await interaction.response.send_message("Admins only.", ephemeral=True)
            return
        ch = interaction.channel
        if not isinstance(ch, (discord.TextChannel, discord.Thread)):
            await interaction.response.send_message("Run this in a text channel.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)

        me = self.bot.user

        # Function: check
        # Purpose: The purpose of this function is to decide if a message should be deleted.
        # Inputs: m
        # Outputs: True or False
        def check(m: discord.Message) -> bool:
            return m.author == me and (everything or not is_report(m))

        # Bulk delete needs Manage Messages; without it, delete one by one (slower, but the bot can
        # always delete its own messages). Messages older than 14 days are deleted one by one either way.
        try:
            gone = await ch.purge(limit=scan, check=check, bulk=True, reason="/oscbot cleanup")
        except discord.Forbidden:
            gone = await ch.purge(limit=scan, check=check, bulk=False, reason="/oscbot cleanup")
        kept = "" if everything else " Kept bingo results."
        await interaction.followup.send(f"🧹 Deleted {len(gone)} OSCBot message(s).{kept}", ephemeral=True)

    # Function: alert
    # Purpose: The purpose of this function is to run /oscbot alert, which posts an admin message for everybody and
    #   saves it for the website.
    # Inputs: interaction, message, channel, pin, ping_everyone
    # Outputs: None
    @app_commands.command(name="alert", description="(Admin) Post a message everybody should see")
    @app_commands.describe(message="What to say. Type \\n for a new line",
                           channel="Where to post it (default: the bingo scoreboard, or here)",
                           pin="Pin it in the channel", ping_everyone="Ping @everyone")
    async def alert(self, interaction: discord.Interaction, message: app_commands.Range[str, 1, 1500],
                    channel: discord.TextChannel | None = None, pin: bool = True, ping_everyone: bool = False):
        if not (is_admin(interaction.user) or await self.bot.is_owner(interaction.user)):
            return await interaction.response.send_message("Admins only.", ephemeral=True)
        ev = db.current_event()
        ch = channel or (self.bot.get_channel(ev["channel_id"]) if ev else None) or interaction.channel
        text = message.replace("\\n", "\n")
        embed = discord.Embed(title="📢 Heads up", description=text, color=0xF1C40F)
        embed.set_footer(text=f"From {interaction.user.display_name}")
        await interaction.response.defer(ephemeral=True)
        try:
            msg = await ch.send("@everyone" if ping_everyone else None, embed=embed,
                                allowed_mentions=discord.AllowedMentions(everyone=ping_everyone))
        except discord.Forbidden:
            return await interaction.followup.send(f"I can't post in {ch.mention}.", ephemeral=True)
        banter.announce("alert", text, interaction.user.id)
        note = ""
        if pin:
            try:
                await msg.pin()
            except discord.HTTPException:
                note = " I couldn't pin it though. I need permission to pin messages there."
        await interaction.followup.send(f"✅ Posted in {ch.mention}.{note}", ephemeral=True)

    # Function: alertclear
    # Purpose: The purpose of this function is to run /oscbot alertclear, which takes the alert off the website.
    # Inputs: interaction
    # Outputs: None
    @app_commands.command(name="alertclear", description="(Admin) Take the current alert off the website")
    async def alertclear(self, interaction: discord.Interaction):
        if not (is_admin(interaction.user) or await self.bot.is_owner(interaction.user)):
            return await interaction.response.send_message("Admins only.", ephemeral=True)
        ok = banter.clear_alert()
        await interaction.response.send_message("✅ Taken down." if ok else "There's no alert up.", ephemeral=True)

    # Function: say
    # Purpose: The purpose of this function is to run /oscbot say, which lets the bot's owner talk through the bot.
    # Inputs: interaction, message, channel, reply_to, image
    # Outputs: None
    @app_commands.command(name="say", description="(Owner) Talk through the bot")
    @app_commands.describe(message="What the bot says. Type \\n for a new line", channel="Where (default: here)",
                           reply_to="Link or ID of a message to reply to", image="A picture or GIF to send with it")
    async def say(self, interaction: discord.Interaction, message: app_commands.Range[str, 1, 1900],
                  channel: discord.TextChannel | None = None, reply_to: str = "",
                  image: discord.Attachment | None = None):
        if not await self.bot.is_owner(interaction.user):
            return await interaction.response.send_message("Nice try.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        ch = channel or interaction.channel
        kwargs = {}
        if image:
            kwargs["file"] = await image.to_file()
        ref = reply_to.strip().rstrip("/").split("/")[-1]
        if ref:
            if not ref.isdigit():
                return await interaction.followup.send("That isn't a message link or ID.", ephemeral=True)
            kwargs["reference"] = ch.get_partial_message(int(ref))
        try:
            await ch.send(message.replace("\\n", "\n"), allowed_mentions=discord.AllowedMentions(everyone=False, roles=False),
                          **kwargs)
        except discord.HTTPException as e:
            return await interaction.followup.send(f"Couldn't send that: {e.text or e}", ephemeral=True)
        await interaction.followup.send("🤫 Sent.", ephemeral=True)

    # Function: on_ready
    # Purpose: The purpose of this function is to post that the bot is back online after an update.
    # Inputs: None
    # Outputs: None
    @commands.Cog.listener()
    async def on_ready(self):
        if not os.path.exists(MARKER):
            return
        try:
            with open(MARKER) as f:
                info = json.load(f)
            os.remove(MARKER)
            ch = self.bot.get_channel(info["channel_id"])
            if ch:
                await ch.send(f"✅ OSCBot is back online on `{info['new']}`.", delete_after=NOTICE_SECONDS)
                if info.get("message_id"):
                    try:
                        old_msg = await ch.fetch_message(info["message_id"])
                        await old_msg.delete(delay=NOTICE_SECONDS)
                    except discord.HTTPException:
                        pass
        except Exception as e:
            log.warning("Couldn't post update confirmation: %s", e)


# Function: setup
# Purpose: The purpose of this function is to add the admin commands to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    await bot.add_cog(Admin(bot))
