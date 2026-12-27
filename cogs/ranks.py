# Rank Commands
# Josh White
# Last Edited: 12/27/2026
# Purpose: Everything for clan ranks: applying, ranking people up, and saving or restoring everybody's ranks. Also reads
#   the onboarding channel.
# Notes: Roles are matched by name, so moving to a new server doesn't need any role IDs changed.

import logging
import os
import re

import discord
import pytz
from discord import app_commands
from discord.ext import commands

from ranks_config import RANKS, is_pvm, next_pvm_rank, previous_pvm_rank
from services import ranks_db
from services.perms import ADMINS_ROLE_ID, is_admin

log = logging.getLogger("oscbot.ranks")
GUILD = discord.Object(id=int(os.getenv("GUILD_ID", "0") or 0))
REVIEW_CHANNEL_ID = int(os.getenv("REVIEW_CHANNEL_ID", "0") or 0)
ONBOARDING_CHANNEL_ID = int(os.getenv("ONBOARDING_CHANNEL_ID", "0") or 0)


# Function: _plain
# Purpose: The purpose of this function is to strip a role name down, so "⚔️ Beast" still matches "Beast".
# Inputs: name
# Outputs: Just the letters and numbers, lowercase
def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


# Function: rank_roles
# Purpose: The purpose of this function is to find the Discord role for every rank in a server.
# Inputs: guild
# Outputs: Dictionary of rank name to role. Ranks with no role are left out
def rank_roles(guild: discord.Guild) -> dict[str, discord.Role]:
    by_name = {_plain(r.name): r for r in guild.roles}
    return {name: by_name[_plain(name)] for name in RANKS if _plain(name) in by_name}


# Function: ranks_of
# Purpose: The purpose of this function is to see which ranks a member has on Discord right now.
# Inputs: member, roles
# Outputs: List of rank names
def ranks_of(member: discord.Member, roles: dict[str, discord.Role]) -> list[str]:
    return [name for name, role in roles.items() if role in member.roles]


# Function: requirements_text
# Purpose: The purpose of this function is to write out what a rank requires.
# Inputs: rank
# Outputs: The requirements as text
def requirements_text(rank: str) -> str:
    rd = RANKS[rank]
    parts = []
    before = rd.get("prereqs") or [p for p in [previous_pvm_rank(rank)] if p]
    if before:
        parts.append(f"**You need first:** {', '.join(before)}")
    for n, g in enumerate(rd["requirements"], start=1):
        parts.append(f"**Group {n}: {'All of these' if g['type'] == 'all' else 'Any ' + str(g['k']) + ' of these'}**")
        parts += [f"• {item}" for item in g["items"]]
    return "\n".join(parts)


# Function: rank_autocomplete
# Purpose: The purpose of this function is to suggest rank names while someone is typing a command.
# Inputs: i, current
# Outputs: List of up to 25 choices
async def rank_autocomplete(i: discord.Interaction, current: str):
    return [app_commands.Choice(name=n, value=n) for n in RANKS if current.lower() in n.lower()][:25]


# Function: give_rank
# Purpose: The purpose of this function is to give someone a rank on Discord and save it. A new PVM rank takes the old
#   PVM role away. Ranks like OG or Ironman are never taken.
# Inputs: member, rank, by
# Outputs: An error message, or None if it worked
async def give_rank(member: discord.Member, rank: str, by) -> str | None:
    roles = rank_roles(member.guild)
    role = roles.get(rank)
    if not role:
        return f"There's no role named **{rank}** in this server."
    if not member.guild.me.top_role > role:
        return f"Move my role above **{role.name}** in Server Settings → Roles."
    saved = ranks_db.merge(ranks_db.get_ranks(member.id), ranks_of(member, roles))
    try:
        await member.add_roles(role, reason=f"Ranked up by {by}")
        old = [r for n, r in roles.items() if is_pvm(rank) and is_pvm(n) and n != rank and r in member.roles]
        if old:
            await member.remove_roles(*old, reason=f"Ranked up to {rank}")
    except discord.Forbidden:
        return "I need the Manage Roles permission, with my role above the rank roles."
    ranks_db.save_ranks(member.id, str(member), ranks_db.with_rank(saved, rank), f"ranked up by {by}")
    return None


class RankButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rank:(?P<act>ok|no):(?P<uid>\d+):(?P<rank>.+)"):
    # Function: __init__
    # Purpose: The purpose of this function is to make an Approve or Deny button for a rank application.
    # Inputs: act, uid, rank
    # Outputs: None
    def __init__(self, act: str, uid: int, rank: str):
        ok = act == "ok"
        super().__init__(discord.ui.Button(label="Approve" if ok else "Deny", custom_id=f"rank:{act}:{uid}:{rank}",
                                           style=discord.ButtonStyle.success if ok else discord.ButtonStyle.danger))
        self.act, self.uid, self.rank = act, uid, rank

    # Function: from_custom_id
    # Purpose: The purpose of this function is to rebuild a button from its ID so it still works after a restart.
    # Inputs: interaction, item, match
    # Outputs: The button
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["uid"]), match["rank"])

    # Function: callback
    # Purpose: The purpose of this function is to approve or deny an application when an admin clicks the button.
    # Inputs: interaction
    # Outputs: None
    async def callback(self, interaction: discord.Interaction):
        if not is_admin(interaction.user):
            return await interaction.response.send_message("Admins only.", ephemeral=True)
        if self.act == "no":
            return await interaction.response.edit_message(
                content=f"❌ <@{self.uid}> → {self.rank} denied by {interaction.user.display_name}", view=None)
        member = interaction.guild.get_member(self.uid)
        if not member:
            return await interaction.response.send_message("They aren't in the server anymore.", ephemeral=True)
        error = await give_rank(member, self.rank, interaction.user)
        if error:
            return await interaction.response.send_message(error, ephemeral=True)
        await interaction.response.edit_message(
            content=f"✅ <@{self.uid}> → {self.rank} approved by {interaction.user.display_name}", view=None)


class Ranks(commands.Cog):
    group = app_commands.Group(name="ranks", description="(Admin) Save and restore everybody's ranks",
                               guild_ids=[GUILD.id])

    # Function: __init__
    # Purpose: The purpose of this function is to save the bot so the commands can use it.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.started = False

    # Function: pull_all
    # Purpose: The purpose of this function is to save the ranks everybody has on Discord. It only reads Discord, and it
    #   never erases a saved rank.
    # Inputs: guild, why
    # Outputs: How many people have a rank, how many changed, and the people whose saved ranks aren't on Discord
    def pull_all(self, guild: discord.Guild, why: str) -> tuple[int, int, dict[int, list[str]]]:
        roles, people, changed, missing = rank_roles(guild), 0, 0, {}
        saved = ranks_db.everybody()
        for m in guild.members:
            if m.bot:
                continue
            seen = ranks_of(m, roles)
            new = ranks_db.merge(saved.get(m.id, []), seen)
            people += bool(new)
            changed += ranks_db.save_ranks(m.id, str(m), new, why)
            if gone := [r for r in new if r not in seen]:
                missing[m.id] = gone
        return people, changed, missing

    # Function: on_ready
    # Purpose: The purpose of this function is to save everybody's ranks and read the onboarding channel once the bot is
    #   online.
    # Inputs: None
    # Outputs: None
    @commands.Cog.listener()
    async def on_ready(self):
        guild = self.bot.get_guild(GUILD.id)
        if self.started or not guild:   # on_ready also runs after a reconnect
            return
        self.started = True
        people, changed, missing = self.pull_all(guild, "startup")
        log.info("Ranks saved for %s people (%s changed, %s missing a role)", people, changed, len(missing))
        channel = self.bot.get_channel(ONBOARDING_CHANNEL_ID)
        if channel:
            try:
                async for message in channel.history(limit=100, oldest_first=False):
                    self.read_onboarding(message)
            except discord.HTTPException as e:
                log.warning("Couldn't read the onboarding channel: %s", e)

    # Function: on_member_update
    # Purpose: The purpose of this function is to keep the saved ranks up to date when someone's roles change by hand.
    # Inputs: before, after
    # Outputs: None
    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if after.guild.id == GUILD.id and before.roles != after.roles:
            seen = ranks_of(after, rank_roles(after.guild))
            ranks_db.save_ranks(after.id, str(after), ranks_db.merge(ranks_db.get_ranks(after.id), seen), "role changed")

    # Function: on_message
    # Purpose: The purpose of this function is to save a player's info when they post in the onboarding channel.
    # Inputs: message
    # Outputs: None
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if ONBOARDING_CHANNEL_ID and message.channel.id == ONBOARDING_CHANNEL_ID:
            self.read_onboarding(message)

    # Function: read_onboarding
    # Purpose: The purpose of this function is to pull the name, RSN and recruiter out of an onboarding post and save it.
    # Inputs: message
    # Outputs: None
    def read_onboarding(self, message: discord.Message):
        if message.author.bot:
            return
        data = {"discord_id": message.author.id, "name": str(message.author),
                "joined": message.created_at.astimezone(pytz.timezone("US/Eastern")).date().isoformat()}
        for key, pattern in (("alias", r"Preferred Name:\s*(.*?)(?:\n|$)"), ("rsn", r"RSN:\s*([^|\n]+)"),
                             ("recruited_by", r"Recruited by:\s*(.*?)(?:\n|$)")):
            found = re.search(pattern, message.content, re.IGNORECASE)
            if not found:
                return
            data[key] = found.group(1).strip()
        ranks_db.save_onboarding(data)

    # Function: applyrank
    # Purpose: The purpose of this function is to run /applyrank, which sends a rank application to the admins.
    # Inputs: i, rank, reason
    # Outputs: None
    @app_commands.command(name="applyrank", description="Apply for a rank (notifies admins)")
    @app_commands.guilds(GUILD)
    @app_commands.describe(rank="Pick a rank", reason="Why you should get it")
    @app_commands.autocomplete(rank=rank_autocomplete)
    async def applyrank(self, i: discord.Interaction, rank: str, reason: app_commands.Range[str, 1, 1000]):
        if rank not in RANKS:
            return await i.response.send_message(f"Pick one of these: {', '.join(RANKS)}.", ephemeral=True)
        ch = i.guild.get_channel(REVIEW_CHANNEL_ID)
        if not ch:
            return await i.response.send_message("The review channel isn't set up yet. Tell an admin.", ephemeral=True)
        have = ranks_db.merge(ranks_db.get_ranks(i.user.id), ranks_of(i.user, rank_roles(i.guild)))
        embed = discord.Embed(title="New rank application", color=discord.Color.blurple(),
                              description=f"**Who:** {i.user.mention}\n**Wants:** {rank}\n"
                                          f"**Has now:** {', '.join(have) or 'nothing'}\n**Reason:** {reason}")
        view = discord.ui.View(timeout=None)
        view.add_item(RankButton("ok", i.user.id, rank))
        view.add_item(RankButton("no", i.user.id, rank))
        await ch.send(content=f"<@&{ADMINS_ROLE_ID}>" if ADMINS_ROLE_ID else None, embed=embed, view=view)
        await i.response.send_message("✅ Sent! An admin will look at it.", ephemeral=True)

    # Function: rankup
    # Purpose: The purpose of this function is to run /rankup, which lets an admin give someone a rank.
    # Inputs: i, user, rank
    # Outputs: None
    @app_commands.command(name="rankup", description="(Admin) Give someone a rank")
    @app_commands.guilds(GUILD)
    @app_commands.autocomplete(rank=rank_autocomplete)
    async def rankup(self, i: discord.Interaction, user: discord.Member, rank: str):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        if rank not in RANKS:
            return await i.response.send_message(f"Pick one of these: {', '.join(RANKS)}.", ephemeral=True)
        error = await give_rank(user, rank, i.user)
        await i.response.send_message(error or f"✅ {user.mention} is now **{rank}**.", ephemeral=bool(error))

    # Function: pvmrankup
    # Purpose: The purpose of this function is to run /pvmrankup, which shows the user's PVM rank and what the next one
    #   needs.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="pvmrankup", description="See your PVM rank and what you need for the next one")
    @app_commands.guilds(GUILD)
    async def pvmrankup(self, i: discord.Interaction):
        have = ranks_db.merge(ranks_db.get_ranks(i.user.id), ranks_of(i.user, rank_roles(i.guild)))
        now = next((r for r in have if is_pvm(r)), None)
        nxt = next_pvm_rank(now)
        text = f"**Your PVM rank:** {now or 'none yet'}\n"
        text += f"**Next up:** {nxt}\n\n{requirements_text(nxt)}" if nxt else "You're at the top of the ladder. 🎉"
        await i.response.send_message(embed=discord.Embed(title="PVM rank", description=text, color=discord.Color.teal()),
                                      ephemeral=True)

    # Function: listroles
    # Purpose: The purpose of this function is to run /listroles, which shows an admin which rank goes with which role.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="listroles", description="(Admin) Show which role each rank uses")
    @app_commands.guilds(GUILD)
    async def listroles(self, i: discord.Interaction):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        roles = rank_roles(i.guild)
        await i.response.send_message("\n".join(
            f"{n}: {roles[n].mention + ' · ' + str(len(roles[n].members)) + ' people' if n in roles else '❌ no role with this name'}"
            for n in RANKS), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    # Function: pull
    # Purpose: The purpose of this function is to run /ranks pull, which saves everybody's current ranks from Discord.
    # Inputs: i
    # Outputs: None
    @group.command(name="pull", description="(Admin) Save everybody's current ranks. Changes nothing on Discord")
    async def pull(self, i: discord.Interaction):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        people, changed, missing = self.pull_all(i.guild, f"pulled by {i.user}")
        roles = rank_roles(i.guild)
        text = f"✅ Saved ranks for **{people}** people. {changed} changed."
        if len(roles) < len(RANKS):
            text += f"\n⚠️ No role in this server for: {', '.join(n for n in RANKS if n not in roles)}"
        if missing:
            text += f"\n⚠️ {len(missing)} people are missing a role they should have. See them with `/ranks restore`."
        await i.followup.send(text, ephemeral=True)

    # Function: restore
    # Purpose: The purpose of this function is to run /ranks restore, which gives people back the ranks they're missing.
    #   It only shows a list until confirm is turned on, and it never takes a role away.
    # Inputs: i, confirm, make_roles
    # Outputs: None
    @group.command(name="restore", description="(Admin) Give people back the ranks they're missing")
    @app_commands.describe(confirm="Leave off to only see who would get what",
                           make_roles="Also make any rank roles this server doesn't have")
    async def restore(self, i: discord.Interaction, confirm: bool = False, make_roles: bool = False):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        _, _, missing = self.pull_all(i.guild, f"pulled by {i.user}")
        roles = rank_roles(i.guild)
        if not confirm:
            text = "\n".join(f"<@{u}>: {', '.join(r)}" for u, r in missing.items())
            return await i.followup.send(f"These people would get these ranks:\n{text}"[:1900] +
                                         "\n\nRun it again with `confirm` on to do it." if text
                                         else "Nobody is missing a rank.", ephemeral=True,
                                         allowed_mentions=discord.AllowedMentions.none())
        given, failed = 0, 0
        try:
            if make_roles:
                for name in RANKS:
                    if name not in roles:
                        roles[name] = await i.guild.create_role(name=name, reason="Rank role")
        except discord.Forbidden:
            return await i.followup.send("I need the Manage Roles permission.", ephemeral=True)
        for uid, names in missing.items():
            member, add = i.guild.get_member(uid), [roles[n] for n in names if n in roles]
            try:
                if member and add:
                    await member.add_roles(*add, reason=f"Ranks restored by {i.user}")
                    given += 1
                failed += len(add) < len(names)
            except discord.HTTPException:
                failed += 1
        await i.followup.send(f"✅ Gave ranks back to {given} people." +
                              (f" {failed} didn't fully work. Check that my role is above the rank roles, and that every "
                               "rank has a role (`/listroles`)." if failed else ""), ephemeral=True)

    # Function: remove
    # Purpose: The purpose of this function is to run /ranks remove, which takes a rank away on purpose.
    # Inputs: i, user, rank
    # Outputs: None
    @group.command(name="remove", description="(Admin) Take a rank away from someone")
    @app_commands.autocomplete(rank=rank_autocomplete)
    async def remove(self, i: discord.Interaction, user: discord.Member, rank: str):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        role = rank_roles(i.guild).get(rank)
        try:
            if role and role in user.roles:
                await user.remove_roles(role, reason=f"Rank removed by {i.user}")
        except discord.Forbidden:
            return await i.followup.send("I can't take that role away. Move my role above it.", ephemeral=True)
        left = [r for r in ranks_db.get_ranks(user.id) if r != rank]
        ranks_db.save_ranks(user.id, str(user), left, f"removed by {i.user}")
        await i.followup.send(f"✅ {user.mention} no longer has **{rank}**.", ephemeral=True)


# Function: setup
# Purpose: The purpose of this function is to set up the rank tables and add the rank commands to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    ranks_db.init()
    bot.add_dynamic_items(RankButton)
    await bot.add_cog(Ranks(bot))
