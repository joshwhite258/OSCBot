# OSCBot (main file)
# Josh White
# Last Edited: 12/27/2026
# Purpose: Starts the Discord bot, loads everything in cogs/, and has a few small commands.

import logging
import os
import sys

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()   # has to run before the cogs load, since they read these too
GUILD_ID = int(os.getenv("GUILD_ID", "0") or 0)
TOKEN = os.getenv("TOKEN")

from services.perms import ADMINS_ROLE_ID, is_admin   # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s",
                    handlers=[logging.StreamHandler(), logging.FileHandler("botty.log")])
logger = logging.getLogger("oscbot")

if not all([TOKEN, GUILD_ID]):
    logger.error("Missing TOKEN or GUILD_ID in .env")
    sys.exit(1)

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
guild_scope = discord.Object(id=GUILD_ID)


class OSCBot(commands.Bot):
    # Function: setup_hook
    # Purpose: The purpose of this function is to load every file in cogs/ and sync the slash commands when the bot
    #   starts.
    # Inputs: None
    # Outputs: None
    async def setup_hook(self):
        cogs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cogs")
        for fn in sorted(os.listdir(cogs_dir)):
            if fn.endswith(".py") and not fn.startswith("_"):
                try:
                    await self.load_extension(f"cogs.{fn[:-3]}")
                    logger.info(f"Loaded cogs.{fn[:-3]}")
                except Exception:   # one broken file shouldn't take the whole bot down
                    logger.exception(f"Failed to load cogs.{fn[:-3]}")
        try:
            logger.info(f"Synced {len(await self.tree.sync(guild=guild_scope))} commands")
        except Exception:
            logger.exception("Command sync failed")

    # Function: on_ready
    # Purpose: The purpose of this function is to log that the bot is online.
    # Inputs: None
    # Outputs: None
    async def on_ready(self):
        logger.info(f"Logged in as {self.user}")


bot = OSCBot(command_prefix="!", intents=intents, help_command=None)
tree = bot.tree


# Function: ping
# Purpose: The purpose of this function is to run /ping, which checks if the bot is alive.
# Inputs: inter
# Outputs: None
@tree.command(name="ping", description="Simple health check")
@app_commands.guilds(guild_scope)
async def ping(inter: discord.Interaction):
    await inter.response.send_message(f"Pong! Latency: {bot.latency * 1000:.2f}ms", ephemeral=True)


# Function: setname
# Purpose: The purpose of this function is to run /setname, which changes the user's server nickname.
# Inputs: inter, nickname
# Outputs: None
@tree.command(name="setname", description="Change your server nickname")
@app_commands.guilds(guild_scope)
async def setname(inter: discord.Interaction, nickname: app_commands.Range[str, 1, 32]):
    try:
        await inter.user.edit(nick=nickname)
        await inter.response.send_message(f"✅ Nickname set to **{nickname}**", ephemeral=True)
    except discord.Forbidden:
        await inter.response.send_message("I can't change yours. I need Manage Nicknames and a role above yours.",
                                          ephemeral=True)


# Function: debug_setup
# Purpose: The purpose of this function is to run /debug_setup, which checks the channels, admin role, ranks and
#   permissions. Run it after moving to a new server.
# Inputs: inter
# Outputs: None
@tree.command(name="debug_setup", description="(Admin) Check that everything is set up right")
@app_commands.guilds(guild_scope)
async def debug_setup(inter: discord.Interaction):
    if not is_admin(inter.user):
        return await inter.response.send_message("Admins only.", ephemeral=True)
    from cogs import dink, ranks
    guild, me = inter.guild, inter.guild.me
    roles = ranks.rank_roles(guild)
    too_high = [n for n, r in roles.items() if not me.top_role > r]
    checks = [
        (guild.get_role(ADMINS_ROLE_ID), "Admin role", "set ADMINS_ROLE_ID in .env"),
        (guild.get_channel(ranks.REVIEW_CHANNEL_ID), "Rank review channel", "set REVIEW_CHANNEL_ID in .env"),
        (guild.get_channel(ranks.ONBOARDING_CHANNEL_ID), "Onboarding channel", "set ONBOARDING_CHANNEL_ID in .env"),
        (guild.get_channel(dink.DROPS_CHANNEL_ID), "Drops channel", "set DROPS_CHANNEL_ID in .env"),
        (dink.SECRET, "Dink receiver", "set DINK_SECRET in .env"),
        (dink.PUBLIC_URL, "Personal Dink links", "set DINK_PUBLIC_URL in .env"),
        (me.guild_permissions.manage_roles, "Manage Roles", "give me this permission"),
        (me.guild_permissions.manage_channels, "Manage Channels", "give me this permission"),
        (len(roles) == len(ranks.RANKS), "Every rank has a role",
         "missing " + ", ".join(n for n in ranks.RANKS if n not in roles)),
        (not too_high, "My role is above the rank roles", "I'm below " + ", ".join(too_high)),
    ]
    await inter.response.send_message("\n".join(f"✅ {name}" if ok else f"❌ {name}: {fix}" for ok, name, fix in checks),
                                      ephemeral=True)


if __name__ == "__main__":
    bot.run(TOKEN, log_handler=None)
