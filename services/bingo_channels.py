# Bingo Channels
# Josh White
# Last Edited: 12/27/2026
# Purpose: Makes and manages the Discord category, channels and team roles for a bingo.
# Notes: Channel access goes through the team role, so adding someone to a team is just giving them the role.

import logging

import discord

log = logging.getLogger("oscbot.channels")
P = discord.PermissionOverwrite
BOT = P(view_channel=True, send_messages=True, embed_links=True, attach_files=True, read_message_history=True,
        manage_messages=True, manage_channels=True, connect=True)
READ_ONLY = P(view_channel=True, send_messages=False, add_reactions=True, read_message_history=True,
              create_public_threads=False, create_private_threads=False)
HIDDEN = P(view_channel=False)


# Function: _admins
# Purpose: The purpose of this function is to get the channel permissions for the admin role.
# Inputs: guild, admins_role_id
# Outputs: Dictionary of permissions, empty if there's no admin role
def _admins(guild: discord.Guild, admins_role_id: int):
    r = guild.get_role(admins_role_id) if admins_role_id else None
    return {r: P(view_channel=True, send_messages=True, connect=True, speak=True, manage_messages=True)} if r else {}


# Function: slug
# Purpose: The purpose of this function is to turn a team name into something that works as a channel name.
# Inputs: name
# Outputs: The channel name
def slug(name: str) -> str:
    return "-".join(name.lower().split())[:80] or "team"


# Function: names
# Purpose: The purpose of this function is to work out the channel names for a team, with its emoji in front.
# Inputs: team
# Outputs: Dictionary with the chat, loot and voice names
def names(team) -> dict:
    e = (team["emoji"] or "").strip()
    pre = f"{e}-" if e else ""
    return {"chat": f"{pre}{slug(team['name'])}-chat", "loot": f"{pre}{slug(team['name'])}-loot",
            "voice": f"{e or '🔊'} {team['name']}"[:100]}


# Function: create_space
# Purpose: The purpose of this function is to make the category and scoreboard channel for a bingo.
# Inputs: guild, event_name, admins_role_id
# Outputs: The category and the scoreboard channel
async def create_space(guild: discord.Guild, event_name: str, admins_role_id: int):
    cat = await guild.create_category(event_name[:100], reason="Bingo created",
                                      overwrites={guild.me: BOT, **_admins(guild, admins_role_id)})
    board = await guild.create_text_channel(
        "🏆-scoreboard", category=cat, reason="Bingo scoreboard",
        topic=f"Live board + standings for {event_name}. Updates automatically.",
        overwrites={guild.default_role: READ_ONLY, guild.me: BOT, **_admins(guild, admins_role_id)})
    return cat, board


# Function: _member
# Purpose: The purpose of this function is to find a member in the server.
# Inputs: guild, uid
# Outputs: The member, or None if they left
async def _member(guild: discord.Guild, uid: int) -> discord.Member | None:
    m = guild.get_member(uid)
    if m:
        return m
    try:
        return await guild.fetch_member(uid)
    except discord.HTTPException:
        return None


# Function: team_space
# Purpose: The purpose of this function is to make or update a team's role and its chat, loot and voice
#   channels.
# Inputs: guild, category, event_name, team, color, admins_role_id
# Outputs: Dictionary of the IDs to save
async def team_space(guild: discord.Guild, category: discord.CategoryChannel, event_name: str, team,
                     color: tuple[int, int, int], admins_role_id: int) -> dict:
    role = guild.get_role(team["role_id"]) if team["role_id"] else None
    colour = discord.Colour.from_rgb(*color)
    if role:
        await role.edit(colour=colour, reason="Bingo team updated")
    else:
        role = await guild.create_role(name=f"{team['name']} · {event_name}"[:100], colour=colour, mentionable=True,
                                       reason="Bingo team")
    admins = _admins(guild, admins_role_id)
    team_rw = P(view_channel=True, send_messages=True, attach_files=True, embed_links=True, read_message_history=True)
    chat_ow = {guild.default_role: HIDDEN, role: team_rw, guild.me: BOT, **admins}
    loot_ow = {guild.default_role: HIDDEN, role: READ_ONLY, guild.me: BOT, **admins}
    voice_ow = {guild.default_role: HIDDEN, role: P(view_channel=True, connect=True, speak=True, stream=True,
                                                    use_voice_activation=True), guild.me: BOT, **admins}

    # Function: text
    # Purpose: The purpose of this function is to make a text channel, or update it if it already exists.
    # Inputs: existing_id, name, ow, topic
    # Outputs: The channel
    async def text(existing_id, name, ow, topic):
        ch = guild.get_channel(existing_id) if existing_id else None
        if ch:
            await ch.edit(overwrites=ow)
            return ch
        return await guild.create_text_channel(name, category=category, overwrites=ow, topic=topic, reason="Bingo team")

    n = names(team)
    chat = await text(team["chat_channel_id"], n["chat"], chat_ow, f"{team['name']} team chat for {event_name}")
    loot = await text(team["drops_channel_id"], n["loot"], loot_ow,
                      f"{team['name']}'s bingo drops, posted automatically from Dink")
    voice = guild.get_channel(team["voice_channel_id"]) if team["voice_channel_id"] else None
    if voice:
        await voice.edit(overwrites=voice_ow)
    else:
        voice = await guild.create_voice_channel(n["voice"], category=category, overwrites=voice_ow,
                                                 reason="Bingo team")
    return {"role_id": role.id, "chat_channel_id": chat.id, "drops_channel_id": loot.id, "voice_channel_id": voice.id}


# Function: sync_roles
# Purpose: The purpose of this function is to give or take a team role from a list of people.
# Inputs: guild, role_id, add, remove
# Outputs: List of the user IDs that couldn't be updated
async def sync_roles(guild: discord.Guild, role_id: int | None, add: list[int], remove: list[int]) -> list[int]:
    role = guild.get_role(role_id) if role_id else None
    if not role:
        return []
    failed = []
    for uid, adding in [(u, True) for u in add] + [(u, False) for u in remove]:
        m = await _member(guild, uid)
        try:
            if m and adding and role not in m.roles:
                await m.add_roles(role, reason="Bingo team")
            elif m and not adding and role in m.roles:
                await m.remove_roles(role, reason="Bingo team")
            elif not m:
                failed.append(uid)
        except discord.HTTPException:
            failed.append(uid)
    return failed


# Function: delete_team_space
# Purpose: The purpose of this function is to delete a team's channels and role.
# Inputs: guild, team
# Outputs: None
async def delete_team_space(guild: discord.Guild, team):
    for cid in (team["chat_channel_id"], team["drops_channel_id"], team["voice_channel_id"]):
        ch = guild.get_channel(cid) if cid else None
        if ch:
            try:
                await ch.delete(reason="Bingo team removed")
            except discord.HTTPException as e:
                log.warning("Couldn't delete channel %s: %s", cid, e)
    role = guild.get_role(team["role_id"]) if team["role_id"] else None
    if role:
        try:
            await role.delete(reason="Bingo team removed")
        except discord.HTTPException as e:
            log.warning("Couldn't delete role %s: %s", team["role_id"], e)


# Function: lock_team_chats
# Purpose: The purpose of this function is to make the team chats read-only after a bingo ends.
# Inputs: guild, teams
# Outputs: None
async def lock_team_chats(guild: discord.Guild, teams):
    for t in teams:
        ch = guild.get_channel(t["chat_channel_id"]) if t["chat_channel_id"] else None
        role = guild.get_role(t["role_id"]) if t["role_id"] else None
        if ch and role:
            try:
                await ch.set_permissions(role, overwrite=READ_ONLY, reason="Bingo ended")
            except discord.HTTPException:
                pass


# Function: rename_team_space
# Purpose: The purpose of this function is to rename a team's role and channels after /bingo rename.
# Inputs: guild, event_name, team, color
# Outputs: None
async def rename_team_space(guild: discord.Guild, event_name: str, team, color: tuple[int, int, int]):
    role = guild.get_role(team["role_id"]) if team["role_id"] else None
    if role:
        await role.edit(name=f"{team['name']} · {event_name}"[:100], colour=discord.Colour.from_rgb(*color),
                        reason="Bingo team renamed")
    n = names(team)
    for cid, new in ((team["chat_channel_id"], n["chat"]), (team["drops_channel_id"], n["loot"]),
                     (team["voice_channel_id"], n["voice"])):
        ch = guild.get_channel(cid) if cid else None
        if ch and ch.name != new:
            await ch.edit(name=new, reason="Bingo team renamed")


# Function: archive_space
# Purpose: The purpose of this function is to make a bingo's channels read-only, delete the voice channels, and
#   move it to the bottom.
# Inputs: guild, category, event_name, teams
# Outputs: How many channels were kept
async def archive_space(guild: discord.Guild, category: discord.CategoryChannel, event_name: str, teams) -> int:
    kept = 0
    for ch in list(category.channels):
        if isinstance(ch, discord.VoiceChannel):
            try:
                await ch.delete(reason="Bingo archived")
            except discord.HTTPException:
                pass
            continue
        for target, ow in list(ch.overwrites.items()):
            if target == guild.me:
                continue
            if ow.view_channel is not False:
                ow.update(send_messages=False, add_reactions=False, create_public_threads=False,
                          create_private_threads=False, send_messages_in_threads=False)
                await ch.set_permissions(target, overwrite=ow, reason="Bingo archived")
        kept += 1
    name = f"📦 {event_name}"[:100]
    try:
        await category.edit(name=name, position=len(guild.categories), reason="Bingo archived")
    except discord.HTTPException:
        await category.edit(name=name, reason="Bingo archived")
    return kept
