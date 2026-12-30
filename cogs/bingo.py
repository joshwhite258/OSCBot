# Bingo Commands
# Josh White
# Last Edited: 12/30/2026
# Purpose: The /bingo and /rsn commands. Runs the whole bingo: teams, tiles, live board, submissions and
#   approvals.
# Notes: Drops from Dink come in through record() (see cogs/dink.py), so the boards fill in by themselves.

import asyncio
import csv
import hashlib
import io
import json
import logging
import os
import re
import time

import discord
from discord import app_commands
from discord.ext import commands

from services import bingo_db as db
from services import banter
from services import shots
from services import board
from services import xp
from services import bingo_channels as chans
from services.perms import ADMINS_ROLE_ID, is_admin

log = logging.getLogger("oscbot.bingo")
GUILD = discord.Object(id=int(os.getenv("GUILD_ID", "0") or 0))
TYPES = [app_commands.Choice(name="Drop (auto from Dink)", value="drop"),
         app_commands.Choice(name="Boss KC (auto from Dink)", value="kc"),
         app_commands.Choice(name="XP the whole team gains (auto)", value="xp"),
         app_commands.Choice(name="Set (one of each item, admins approve each one)", value="set"),
         app_commands.Choice(name="Manual (dry streaks, anything else)", value="manual")]
MOST = 1_000_000_000   # biggest number a tile can need
LATE = 60 * 60         # seconds players have to send in proof after a bingo ends
GOLD, GREEN, BLUE, GREY = 0xF1C40F, 0x2ECC71, 0x3498DB, 0x95A5A6
SQUARES = {"red": "🟥", "blue": "🟦", "green": "🟩", "purple": "🟪", "orange": "🟧", "yellow": "🟨",
           "white": "⬜", "brown": "🟫"}
COLORS = [app_commands.Choice(name=c.title(), value=c) for c in board.ORDER]
PERM_HELP = ("I'm missing permissions. Give my role **Manage Channels** and **Manage Roles**, and drag my role "
             "above the team roles in Server Settings → Roles.")
TEMPLATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bingo_tiles_example.csv")


# Function: badge
# Purpose: The purpose of this function is to get the emoji for a team, or a colored square if it doesn't have
#   one.
# Inputs: team
# Outputs: The emoji
def badge(team) -> str:
    return (team["emoji"] or "").strip() or SQUARES.get(team["color"], "⬛")


# Function: amount
# Purpose: The purpose of this function is to read a number the way people type it, like 5m, 250k or 5,000,000.
# Inputs: text
# Outputs: The number
def amount(text: str) -> int:
    text = text.strip().lower().replace(",", "")
    size = {"k": 1_000, "m": 1_000_000}.get(text[-1:], 1)
    return round(float(text[:-1]) * size) if size > 1 else int(text)


# Function: bad_tile
# Purpose: The purpose of this function is to check what a tile is tracking before it goes on the board.
# Inputs: kind, parts
# Outputs: What's wrong, or None if it's fine
def bad_tile(kind: str, parts: list[str]) -> str | None:
    if kind == "manual":
        return None
    if not parts:
        return "Drop, KC, XP and set tiles need `match` (item, boss or skill names)."
    if kind == "set" and (len(parts) < 2 or len({db.plain(p) for p in parts}) < len(parts)):
        return "A set needs at least two different items in `match`."
    wrong = [p.strip() for p in parts if p.strip().lower() not in xp.SKILLS] if kind == "xp" else []
    return f"Not a skill: {', '.join(wrong)}. Use skill names, or `overall` for all of them." if wrong else None


# Function: tile_line
# Purpose: The purpose of this function is to write out one tile and how it's tracked.
# Inputs: t
# Outputs: One line of text
def tile_line(t) -> str:
    if t["type"] == "xp":
        return f"**{db.label(t)} {t['name']}**: {t['qty']:,} {' + '.join(db.patterns(t))} XP as a team · {t['points']} pt"
    if t["type"] == "set":
        return f"**{db.label(t)} {t['name']}**: one of each ({', '.join(db.patterns(t))}) · {t['points']} pt"
    what = {"drop": "drop", "kc": "kills", "manual": "manual"}[t["type"]]
    match = ", ".join(db.patterns(t)) if t["type"] != "manual" else ""
    if db.sources(t):
        match += f" from {' or '.join(db.sources(t))}"
    return f"**{db.label(t)} {t['name']}**: {t['qty']}× {what}{f' ({match})' if match else ''} · {t['points']} pt"


# ------------------------------------------------------------------ manual submit approval (survives restarts)
class ReviewButton(discord.ui.DynamicItem[discord.ui.Button], template=r"bingo:(?P<act>ok|no):(?P<sid>\d+)"):
    # Function: __init__
    # Purpose: The purpose of this function is to make an Approve or Deny button for a submission.
    # Inputs: act, sid
    # Outputs: None
    def __init__(self, act: str, sid: int):
        ok = act == "ok"
        super().__init__(discord.ui.Button(label="Approve" if ok else "Deny", emoji="✅" if ok else "❌",
                                           style=discord.ButtonStyle.success if ok else discord.ButtonStyle.danger,
                                           custom_id=f"bingo:{act}:{sid}"))
        self.act, self.sid = act, sid

    # Function: from_custom_id
    # Purpose: The purpose of this function is to rebuild a button from its ID so it still works after a
    #   restart.
    # Inputs: interaction, item, match
    # Outputs: The button
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["sid"]))

    # Function: callback
    # Purpose: The purpose of this function is to approve or deny a submission when an admin clicks the button.
    # Inputs: interaction
    # Outputs: None
    async def callback(self, interaction: discord.Interaction):
        if not is_admin(interaction.user):
            return await interaction.response.send_message("Admins only.", ephemeral=True)
        sub, ev = db.get_submission(self.sid), db.current_event()
        if sub and (not ev or ev["id"] != sub["event_id"] or ev["status"] not in db.LIVE):
            db.expire_submissions(sub["event_id"])
            await interaction.response.edit_message(view=None)
            return await interaction.followup.send("That bingo is over, so this doesn't count.", ephemeral=True)
        tile = db.tile_by_id(sub["tile_id"]) if sub else None
        if (self.act == "ok" and sub and sub["status"] == "pending" and sub["part"]
                and sub["part"] not in db.parts_left(ev["id"], sub["team_id"], tile)):
            return await interaction.response.send_message(
                f"They already have **{sub['part']}** for this one, so deny it.", ephemeral=True)
        if not sub or not db.review_submission(self.sid, "approved" if self.act == "ok" else "denied", interaction.user.id):
            return await interaction.response.send_message("Already reviewed.", ephemeral=True)
        embed = interaction.message.embeds[0] if interaction.message.embeds else discord.Embed()
        if self.act == "ok":
            embed.color = GREEN
            embed.set_footer(text=f"✅ Approved by {interaction.user.display_name}")
            await interaction.response.edit_message(embed=embed, view=None)
            cog: "Bingo" = interaction.client.get_cog("Bingo")
            await cog.record(ev, sub["team_id"], tile, sub["discord_id"], None,
                             sub["part"] or sub["note"] or tile["name"], sub["qty"], "manual", sub["proof_url"],
                             interaction.message.jump_url)
        else:
            embed.color = GREY
            embed.set_footer(text=f"❌ Denied by {interaction.user.display_name}")
            await interaction.response.edit_message(embed=embed, view=None)


# Function: review_view
# Purpose: The purpose of this function is to put the Approve and Deny buttons together for a submission.
# Inputs: sid
# Outputs: The buttons to attach to a message
def review_view(sid: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(ReviewButton("ok", sid))
    v.add_item(ReviewButton("no", sid))
    return v


# ------------------------------------------------------------------ approving a finished tile (survives restarts)
class TileButton(discord.ui.DynamicItem[discord.ui.Button], template=r"bingo:tile:(?P<act>ok|no):(?P<rid>\d+)"):
    # Function: __init__
    # Purpose: The purpose of this function is to make an Approve or Deny button for a tile Dink finished.
    # Inputs: act, rid
    # Outputs: None
    def __init__(self, act: str, rid: int):
        ok = act == "ok"
        super().__init__(discord.ui.Button(label="Approve" if ok else "Deny", emoji="✅" if ok else "❌",
                                           style=discord.ButtonStyle.success if ok else discord.ButtonStyle.danger,
                                           custom_id=f"bingo:tile:{act}:{rid}"))
        self.act, self.rid = act, rid

    # Function: from_custom_id
    # Purpose: The purpose of this function is to rebuild a button from its ID so it still works after a
    #   restart.
    # Inputs: interaction, item, match
    # Outputs: The button
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["act"], int(match["rid"]))

    # Function: callback
    # Purpose: The purpose of this function is to approve the tile, or take the bad drop back off it. If there's more
    #   than one drop on the tile, it asks which one was bad.
    # Inputs: interaction
    # Outputs: None
    async def callback(self, interaction: discord.Interaction):
        if not is_admin(interaction.user):
            return await interaction.response.send_message("Admins only.", ephemeral=True)
        r, ev, cog = db.get_review(self.rid), db.current_event(), interaction.client.get_cog("Bingo")
        if not r or r["status"] != "waiting" or not ev or ev["id"] != r["event_id"] or ev["status"] not in db.LIVE:
            await interaction.response.edit_message(view=None)
            return await interaction.followup.send("This one's already been handled.", ephemeral=True)
        if self.act == "ok":
            await interaction.response.defer()
            if await cog.approve(ev, r, interaction.user.id):
                await cog.close_review(interaction.message, GREEN, f"✅ Approved by {interaction.user.display_name}")
            return
        drops = db.entries(r["team_id"], r["tile_id"])
        if len(drops) == 1:
            await interaction.response.defer()
            return await cog.deny(ev, r, drops[0]["id"], interaction.message, interaction.user)
        await interaction.response.send_message("Which drop was bad?", ephemeral=True,
                                                view=DenyView(ev, r, drops, interaction.message))


class DenyView(discord.ui.View):
    # Function: __init__
    # Purpose: The purpose of this function is to list the drops on a tile so an admin can pick the bad one.
    # Inputs: ev, review, drops, message (the one with the Approve button)
    # Outputs: None
    def __init__(self, ev, review, drops: list, message: discord.Message):
        super().__init__(timeout=300)
        pick = discord.ui.Select(placeholder="Take off...", options=[
            discord.SelectOption(label=f"{i}. {d['item']}"[:100], description=(d["rsn"] or "")[:100], value=str(d["id"]))
            for i, d in enumerate(drops[-25:], start=1)])

        # Function: chosen
        # Purpose: The purpose of this function is to take the drop that was picked off the tile.
        # Inputs: interaction
        # Outputs: None
        async def chosen(interaction: discord.Interaction):
            await interaction.response.edit_message(content="Done.", view=None)
            await interaction.client.get_cog("Bingo").deny(ev, review, int(pick.values[0]), message, interaction.user)
        pick.callback = chosen
        self.add_item(pick)


# Function: tile_view
# Purpose: The purpose of this function is to put the Approve and Deny buttons together for a finished tile.
# Inputs: rid
# Outputs: The buttons to attach to a message
def tile_view(rid: int) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    v.add_item(TileButton("ok", rid))
    v.add_item(TileButton("no", rid))
    return v


# ------------------------------------------------------------------ picking a tile (survives restarts)
class PickButton(discord.ui.DynamicItem[discord.ui.Button], template=r"bingo:pick:(?P<pid>\d+):(?P<tid>\d+)"):
    # Function: __init__
    # Purpose: The purpose of this function is to make a button that uses a drop on one tile.
    # Inputs: pid, tid, label
    # Outputs: None
    def __init__(self, pid: int, tid: int, label: str = "Pick"):
        super().__init__(discord.ui.Button(label=label[:80], style=discord.ButtonStyle.primary,
                                           custom_id=f"bingo:pick:{pid}:{tid}"))
        self.pid, self.tid = pid, tid

    # Function: from_custom_id
    # Purpose: The purpose of this function is to rebuild a button from its ID so it still works after a
    #   restart.
    # Inputs: interaction, item, match
    # Outputs: The button
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["pid"]), int(match["tid"]))

    # Function: callback
    # Purpose: The purpose of this function is to use the drop on the tile when the player clicks it. Admins can click
    #   for them.
    # Inputs: interaction
    # Outputs: None
    async def callback(self, interaction: discord.Interaction):
        p = db.get_pick(self.pid)
        if not p or (interaction.user.id != p["discord_id"] and not is_admin(interaction.user)):
            return await interaction.response.send_message("This isn't your drop.", ephemeral=True)
        await interaction.response.defer()
        problem = await interaction.client.get_cog("Bingo").pick(self.pid, self.tid)
        if problem:
            await interaction.followup.send(problem, ephemeral=True)


# Function: pick_view
# Purpose: The purpose of this function is to put a button for each tile together for a drop.
# Inputs: pid, tiles
# Outputs: The buttons to attach to a message
def pick_view(pid: int, tiles: list) -> discord.ui.View:
    v = discord.ui.View(timeout=None)
    for t in tiles[:25]:   # Discord only allows 25 buttons
        v.add_item(PickButton(pid, t["id"], f"{db.label(t)} · {t['name']} ({t['points']} pt)"))
    return v


# ------------------------------------------------------------------ cog
@app_commands.guilds(GUILD)
class Bingo(commands.GroupCog, group_name="bingo", group_description="Clan bingo"):
    # Function: __init__
    # Purpose: The purpose of this function is to save the bot and set up the lock that keeps drops from
    #   counting at the same time.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.lock = asyncio.Lock()
        self.picking = asyncio.Lock()   # keeps two drops from being put on the same tile at once
        self.jobs: set[asyncio.Task] = set()
        self._pending: asyncio.Task | None = None

    # Function: refresh_soon
    # Purpose: The purpose of this function is to wait about 15 seconds and then redraw the board, so a lot of
    #   kills only cause one update.
    # Inputs: ev, delay
    # Outputs: None
    def refresh_soon(self, ev, delay: float = 15):
        if self._pending and not self._pending.done():
            return

        # Function: later
        # Purpose: The purpose of this function is to do the waiting and then the redraw.
        # Inputs: None
        # Outputs: None
        async def later():
            await asyncio.sleep(delay)
            await self.refresh(ev)
        self._pending = asyncio.create_task(later())

    # ---------------------------------------------------------- channels
    # Function: board_channel
    # Purpose: The purpose of this function is to find the channel the board is posted in.
    # Inputs: ev
    # Outputs: The channel, or None
    def board_channel(self, ev):
        return self.bot.get_channel(ev["channel_id"])

    # Function: drops_channel
    # Purpose: The purpose of this function is to find where drops get posted. It tries the team's channel, then
    #   the event's, then the board's.
    # Inputs: ev, team
    # Outputs: The channel, or None
    def drops_channel(self, ev, team=None):
        for cid in ((team["drops_channel_id"] if team else None), ev["drops_channel_id"], ev["channel_id"]):
            ch = self.bot.get_channel(cid) if cid else None
            if ch:
                return ch
        return None

    # Function: _post
    # Purpose: The purpose of this function is to post a message without letting a Discord error stop anything else.
    # Inputs: ch, text, **kwargs
    # Outputs: None
    async def _post(self, ch, text: str, **kwargs):
        try:
            await ch.send(text, **kwargs)
        except discord.HTTPException as e:
            log.warning("Couldn't post in %s: %s", ch, e)

    # ---------------------------------------------------------- core: count progress (used by Dink + approvals)
    # Function: record
    # Purpose: The purpose of this function is to add progress to a tile. This is what Dink drops, approvals and
    #   /bingo adjust all go through.
    # Inputs: ev, team_id, tile, discord_id, rsn, item, qty, via, proof_url, link (the message with the proof)
    # Outputs: True if this just finished the tile, False if not
    async def record(self, ev, team_id: int, tile, discord_id, rsn, item: str, qty: int, via: str,
                     proof_url: str | None = None, link: str | None = None) -> bool:
        if not ev or ev["status"] not in db.LIVE:
            return False
        async with self.lock:
            if tile["type"] == "set" and item not in db.parts_left(ev["id"], team_id, tile):
                return False
            if ev["lockout"]:
                owner = db.first_finishers(ev["id"]).get(tile["id"])
                if owner and owner != team_id:
                    team, winner = db.get_team(team_id), db.get_team(owner)
                    dch = self.drops_channel(ev, team)
                    if dch and tile["type"] not in ("kc", "xp"):
                        await self._post(dch, f"🔒 {db.label(tile)} {tile['name']} was already claimed by "
                                       f"**{winner['name']}**, so this one doesn't count (lockout).")
                    return False
            before = db.team_counts(ev["id"], team_id).get(tile["id"], 0)
            old_lines = self.team_lines(ev, team_id)
            db.add_progress(ev["id"], team_id, tile["id"], discord_id, rsn, item, qty, via, proof_url, link)
            if via == "xp":
                xp.squash(team_id, tile["id"], rsn)
            after = before + qty
            completed = before < tile["qty"] <= after
            team = next((t for t in db.teams(ev["id"]) if t["id"] == team_id), None)
            who = f"<@{discord_id}>" if discord_id else (rsn or "someone")
            dch = self.drops_channel(ev, team)
            if dch and team and not completed and tile["type"] not in ("kc", "xp"):   # these only show on the board
                await self._post(dch, f"📈 **{team['name']}** {db.label(tile)} {tile['name']}: "
                               f"{min(after, tile['qty'])}/{tile['qty']} ({who}, {item})",
                               allowed_mentions=discord.AllowedMentions.none())
            waiting = tile["id"] in db.finished(ev, team_id)[1]
            if completed and team and waiting:
                await self.ask_admins(ev, team, tile, dch)
            elif completed and team:
                await self.celebrate(ev, team, tile, who, item, qty, proof_url, old_lines)
        if not completed or waiting:
            self.refresh_soon(ev)
        if completed:   # a drop somebody is still picking for might only have one tile left now
            job = asyncio.create_task(self.settle(ev["id"], team_id))
            self.jobs.add(job)
            job.add_done_callback(self.jobs.discard)
        return completed

    # Function: celebrate
    # Purpose: The purpose of this function is to announce a tile that counts, with any row or column it finished, and
    #   post the board again.
    # Inputs: ev, team, tile, who, item, qty, proof_url, old_lines (the rows and columns they had before)
    # Outputs: None
    async def celebrate(self, ev, team, tile, who: str, item: str, qty: int, proof_url, old_lines: set[str]):
        dch, team_id = self.drops_channel(ev, team), team["id"]
        if dch and dch != self.board_channel(ev):
            await self._post(dch, f"🎉 **{team['name']}** completed {db.label(tile)} {tile['name']}!")
        note = (f"{'🔒' if ev['lockout'] else '🎉'} **{team['name']}** "
                f"{'claimed' if ev['lockout'] else 'completed'} **{db.label(tile)} {tile['name']}**: "
                + (self.xp_people(ev, team_id, tile) if tile["type"] == "xp"
                   else f"{who} got {item}" + (f" ×{qty}" if qty > 1 else "")))
        new_lines, bonus = self.team_lines(ev, team_id) - old_lines, 0
        if new_lines and ev["line_points"]:
            bonus = len(new_lines) * ev["line_points"]
            note += f"\n🎯 That finishes {' and '.join(sorted(new_lines))}! **+{bonus} bonus points**"
        line = banter.announcer_line(ev, team_id, tile, self.team_rows(ev), bonus)
        if line:
            note += f"\n📣 {line}"
        await self.refresh(ev, repost=True, note=note, thumb=proof_url)

    # ---------------------------------------------------------- admin approval
    # Function: ask_admins
    # Purpose: The purpose of this function is to post a finished tile with its proof so an admin can approve it.
    # Inputs: ev, team, tile, ch
    # Outputs: None
    async def ask_admins(self, ev, team, tile, ch):
        rid = db.add_review(ev["id"], team["id"], tile["id"])
        drops = db.entries(team["id"], tile["id"])
        e = discord.Embed(title=f"🔎 Needs approval: {db.label(tile)} {tile['name']}"[:256], color=BLUE, description="\n".join(
            f"{n}. **{d['item']}** · <@{d['discord_id']}> · <t:{db.unix(d['at'])}:f>"
            + (f" · [proof]({d['link']})" if d["link"] else "") + ("" if d["proof_url"] else " · ⚠️ no screenshot")
            for n, d in enumerate(drops, start=1))[:4000])
        e.add_field(name="Worth", value=f"{tile['points']} pt")
        if db.sources(tile):
            e.add_field(name="Has to be from", value=" or ".join(db.sources(tile)).title()[:1024])
        if ev["password"]:
            e.add_field(name="🔑 Password to look for", value=ev["password"], inline=False)
        picture = next((d["proof_url"] for d in reversed(drops) if d["proof_url"]), None)
        if picture:
            e.set_image(url=picture)
        if not ch:
            return
        try:
            m = await ch.send(embed=e, view=tile_view(rid), allowed_mentions=discord.AllowedMentions.none())
            db.set_link("reviews", rid, m.jump_url)
        except discord.HTTPException as err:
            log.warning("Couldn't ask for approval on %s: %s", db.label(tile), err)

    # Function: approve
    # Purpose: The purpose of this function is to give a team the points for a finished tile.
    # Inputs: ev, review, reviewer
    # Outputs: True if it worked, False if it was already handled
    async def approve(self, ev, review, reviewer: int) -> bool:
        async with self.lock:
            old_lines = self.team_lines(ev, review["team_id"])
            if not db.approve(review["id"], reviewer):
                return False
            last = db.entries(review["team_id"], review["tile_id"])[-1]
            await self.celebrate(ev, db.get_team(review["team_id"]), db.tile_by_id(review["tile_id"]),
                                 f"<@{last['discord_id']}>", last["item"], last["qty"], last["proof_url"], old_lines)
        return True

    # Function: deny
    # Purpose: The purpose of this function is to take a bad drop off a tile and tell the player.
    # Inputs: ev, review, entry_id, message (the one with the buttons), admin
    # Outputs: None
    async def deny(self, ev, review, entry_id: int, message, admin):
        if db.get_review(review["id"])["status"] != "waiting":
            return
        row, tile = db.undo_progress(entry_id), db.tile_by_id(review["tile_id"])
        if not row:
            return
        await self.close_review(message, GREY, f"❌ {row['item']} taken off by {admin.display_name}")
        await self._post(message.channel, f"❌ <@{row['discord_id']}>, your **{row['item']}** for **{db.label(tile)}** wasn't "
                         "approved. Ask an admin if you think that's wrong.",
                         allowed_mentions=discord.AllowedMentions(users=True))
        self.refresh_soon(ev)

    # Function: close_review
    # Purpose: The purpose of this function is to take the buttons off an approval message and say what happened.
    # Inputs: message, color, text
    # Outputs: None
    async def close_review(self, message, color: int, text: str):
        e = message.embeds[0] if message.embeds else discord.Embed()
        e.color = color
        e.set_footer(text=text)
        try:
            await message.edit(embed=e, view=None)
        except discord.HTTPException as err:
            log.warning("Couldn't update an approval message: %s", err)

    # ---------------------------------------------------------- one drop, one tile
    # Function: use_drop
    # Purpose: The purpose of this function is to use a drop on one tile. If it fits more than one that's still open, it
    #   asks the player which one they want.
    # Inputs: ev, team, discord_id, rsn, item, tile_ids, proof_url, link
    # Outputs: None
    async def use_drop(self, ev, team, discord_id: int, rsn: str, item: str, tile_ids: list[int], proof_url=None,
                       link=None):
        async with self.picking:
            left = db.open_tiles(ev["id"], team["id"], tile_ids)
            if len(left) == 1:
                await self.record(ev, team["id"], left[0], discord_id, rsn, item, 1, "dink", proof_url, link)
            if len(left) < 2:
                return
            pid = db.add_pick(ev["id"], team["id"], discord_id, rsn, item, tile_ids, proof_url, link)
            ch = self.drops_channel(ev, team)
            if not ch:
                return
            try:
                m = await ch.send(f"🎯 <@{discord_id}>, your **{item}** fits {len(left)} tiles. Which one do you want it on?",
                                  view=pick_view(pid, left),
                                  allowed_mentions=discord.AllowedMentions(users=True))
                db.set_pick_message(pid, ch.id, m.id)
            except discord.HTTPException as e:
                log.warning("Couldn't ask %s which tile to use for %s: %s", rsn, item, e)

    # Function: pick
    # Purpose: The purpose of this function is to use a waiting drop on the tile that was picked.
    # Inputs: pick_id, tile_id
    # Outputs: What's wrong, or None if it worked
    async def pick(self, pick_id: int, tile_id: int) -> str | None:
        async with self.picking:
            p, ev = db.get_pick(pick_id), db.current_event()
            if p["status"] != "waiting":
                return "That drop was already used."
            if not ev or ev["id"] != p["event_id"] or ev["status"] not in db.LIVE:
                return "That bingo is over."
            left = db.open_tiles(ev["id"], p["team_id"], json.loads(p["tile_ids"]))
            tile = next((t for t in left if t["id"] == tile_id), None)
            if not tile:
                await self.pick_message(p, None, pick_view(p["id"], left) if left else None)
                return "Your team already finished that one. Pick another." if left else "There's nothing left to use it on."
            await self.finish_pick(ev, p, tile)

    # Function: finish_pick
    # Purpose: The purpose of this function is to close a pick and count the drop on its tile.
    # Inputs: ev, p, tile (None if there's nothing left to use it on)
    # Outputs: None
    async def finish_pick(self, ev, p, tile):
        if not db.close_pick(p["id"], "used" if tile else "nothing left"):
            return
        if tile:
            await self.record(ev, p["team_id"], tile, p["discord_id"], p["rsn"], p["item"], 1, "dink", p["proof_url"],
                              p["link"])
            text = f"✅ <@{p['discord_id']}>'s **{p['item']}** went on **{db.label(tile)} {tile['name']}**."
        else:
            text = f"<@{p['discord_id']}>'s **{p['item']}** has no tiles left to go on."
        await self.pick_message(p, text, None)

    # Function: pick_message
    # Purpose: The purpose of this function is to update the message that asked about a pick.
    # Inputs: p, text (None keeps what it says), view
    # Outputs: None
    async def pick_message(self, p, text: str | None, view):
        ch = self.bot.get_channel(p["channel_id"]) if p["channel_id"] else None
        if not ch:
            return
        try:
            await ch.get_partial_message(p["message_id"]).edit(
                **({"content": text} if text else {}), view=view, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("Couldn't update a pick message: %s", e)

    # Function: settle
    # Purpose: The purpose of this function is to finish any waiting drops that only have one tile left, or none. When the
    #   bingo is ending, the rest go on whichever tile is worth the most.
    # Inputs: event_id, team_id (None for every team), ending
    # Outputs: How many were put on a tile
    async def settle(self, event_id: int, team_id: int | None = None, ending: bool = False) -> int:
        done = 0
        async with self.picking:
            for p in db.waiting_picks(event_id, team_id):
                ev = db.get_event(event_id)
                if ev["status"] not in db.LIVE:
                    break
                left = db.open_tiles(event_id, p["team_id"], json.loads(p["tile_ids"]))
                if len(left) < 2 or ending:
                    await self.finish_pick(ev, p, max(left, key=lambda t: t["points"]) if left else None)
                    done += bool(left)
        return done

    # ---------------------------------------------------------- live board (one shared image + standings)
    # Function: team_lines
    # Purpose: The purpose of this function is to find the rows and columns a team has finished.
    # Inputs: ev, team_id
    # Outputs: Set of names, like "row 2"
    def team_lines(self, ev, team_id: int) -> set[str]:
        done, tl = db.finished(ev, team_id)[0], db.tiles(ev["id"])
        return board.full_lines({t["pos"] for t in tl if t["id"] in done}, len(tl))

    # Function: xp_people
    # Purpose: The purpose of this function is to write out who gained what on an XP tile.
    # Inputs: ev, team_id, tile
    # Outputs: One line of text
    def xp_people(self, ev, team_id: int, tile) -> str:
        people = db.tile_people(ev["id"], team_id, tile["id"])
        more = f", and {len(people) - 10} more" if len(people) > 10 else ""
        return ", ".join(f"<@{u}> {xp.short(n)}" for u, n in people[:10]) + more

    # Function: team_rows
    # Purpose: The purpose of this function is to work out every team's points, finished tiles and progress.
    # Inputs: ev
    # Outputs: List of teams, best first
    def team_rows(self, ev) -> list[dict]:
        ts = db.teams(ev["id"])
        tl = db.tiles(ev["id"])
        first = db.first_finishers(ev["id"])
        rows = []
        for idx, t in enumerate(ts):
            counts = db.team_counts(ev["id"], t["id"])
            ok, waiting = db.finished(ev, t["id"])
            done = [x for x in tl if x["id"] in ok]
            extras = sum(x["points"] for x in db.all_tiles(ev["id"]) if x["bonus"] and x["id"] in ok)
            lines = len(board.full_lines({x["pos"] for x in done}, len(tl)))
            bonus = lines * ev["line_points"]
            rows.append({"team": t, "order": idx, "name": t["name"], "color": board.rgb(t["color"], idx), "color_name": t["color"]
                         or board.ORDER[idx % len(board.ORDER)], "counts": counts, "done": len(done),
                         "points": sum(x["points"] for x in done) + bonus + extras, "bonus": bonus, "lines": lines,
                         "extras": extras, "waiting": waiting,
                         "first": {tid: True for tid, team_id in first.items()
                                   if team_id == t["id"] and (ev["lockout"] or tid in ok)}})
        return sorted(rows, key=lambda r: (-r["points"], -r["done"], r["team"]["id"]))

    # Function: shared_file
    # Purpose: The purpose of this function is to draw the board that everybody sees.
    # Inputs: ev, rows
    # Outputs: The image file
    def shared_file(self, ev, rows) -> discord.File:
        tl = db.tiles(ev["id"])
        status = {"setup": "Not started", "active": "LIVE", "checking": "FINAL CHECKS", "ended": "FINAL"}[ev["status"]]
        mode = " · LOCKOUT" if ev["lockout"] else ""
        return discord.File(board.render_shared(ev["name"], f"{status}{mode} · {len(tl)} tiles", tl, rows,
                                                lockout=bool(ev["lockout"])), filename="board.jpg")

    # Function: board_file
    # Purpose: The purpose of this function is to draw one team's board.
    # Inputs: ev, team
    # Outputs: The image file
    def board_file(self, ev, team) -> discord.File:
        tl = db.tiles(ev["id"])
        counts = db.team_counts(ev["id"], team["id"])
        ok, waiting = db.finished(ev, team["id"])
        done = [t for t in tl if t["id"] in ok]
        idx = [t["id"] for t in db.teams(ev["id"])].index(team["id"])
        points = sum(t["points"] for t in db.all_tiles(ev["id"]) if t["id"] in ok) + len(self.team_lines(ev, team["id"])) * ev["line_points"]
        sub = f"{len(done)}/{len(tl)} tiles · {points} pts · {ev['name']}"
        return discord.File(board.render(team["name"], sub, tl, counts, board.rgb(team["color"], idx), waiting),
                            filename=f"board-{team['id']}.jpg")

    # Function: standings_embed
    # Purpose: The purpose of this function is to make the standings message.
    # Inputs: ev, rows
    # Outputs: The embed
    def standings_embed(self, ev, rows=None) -> discord.Embed:
        rows = rows if rows is not None else self.team_rows(ev)
        e = discord.Embed(title=f"🎯 {ev['name']}", color=BLUE if ev["status"] != "ended" else GOLD)
        medals = ["🥇", "🥈", "🥉"]
        e.description = "\n".join(
            f"{medals[i] if i < 3 else '▫️'} {badge(r['team'])} **{r['name']}**: "
            f"{r['points']} pts · {r['done']}/{len(db.tiles(ev['id']))} tiles"
            + (f" · {r['lines']} rows and columns (+{r['bonus']})" if r["bonus"] else "")
            + (f" · +{r['extras']} pets and jars" if r["extras"] else "")
            + (f" · {len(r['waiting'])} waiting on admins" if r["waiting"] else "")
            for i, r in enumerate(rows)) or "No teams yet."
        e.set_footer(text={"setup": "Not started", "active": "Live · updates automatically",
                           "checking": "Over · admins are doing the final checks",
                           "ended": "Final results"}[ev["status"]] +
                     (" · 🔒 Lockout: first team to finish a tile claims it" if ev["lockout"] else "") +
                     (f" · +{ev['line_points']} for a full row or column" if ev["line_points"] else ""))
        return e

    # Function: refresh
    # Purpose: The purpose of this function is to update the board message. With repost on, it posts a new one
    #   at the bottom and deletes the old one.
    # Inputs: ev, repost, note, thumb
    # Outputs: None
    async def refresh(self, ev, repost: bool = False, note: str | None = None, thumb: str | None = None):
        ev = db.get_event(ev["id"])   # fresh copy (message ID may have changed)
        ch = self.board_channel(ev)
        if not ch:
            return
        rows = self.team_rows(ev)
        e = self.standings_embed(ev, rows)
        e.set_image(url="attachment://board.jpg")
        if thumb:
            e.set_thumbnail(url=thumb)
        f = self.shared_file(ev, rows)
        try:
            old = None
            if ev["leaderboard_msg_id"]:
                try:
                    old = await ch.fetch_message(ev["leaderboard_msg_id"])
                except discord.NotFound:
                    old = None
            if old and not repost:
                await old.edit(content=old.content, embed=e, attachments=[f])
                return
            m = await ch.send(content=note, embed=e, file=f)
            db.set_event(ev["id"], leaderboard_msg_id=m.id)
            if old:
                try:
                    await old.delete()
                except discord.HTTPException:
                    pass
        except discord.HTTPException as ex:
            log.warning("Board refresh failed: %s", ex)

    # ---------------------------------------------------------- helpers
    # Function: _need_admin
    # Purpose: The purpose of this function is to stop a command if the user isn't an admin.
    # Inputs: i
    # Outputs: True or False
    async def _need_admin(self, i: discord.Interaction) -> bool:
        if is_admin(i.user):
            return True
        await i.response.send_message("Admins only.", ephemeral=True)
        return False

    # Function: _need_event
    # Purpose: The purpose of this function is to stop a command if there's no bingo, or if it already started
    #   when setup_only is on.
    # Inputs: i, setup_only
    # Outputs: The event, or None
    async def _need_event(self, i: discord.Interaction, setup_only=False):
        ev = db.current_event()
        if not ev:
            await i.response.send_message("No bingo right now. An admin can start one with `/bingo create`.", ephemeral=True)
            return None
        if setup_only and ev["status"] != "setup":
            await i.response.send_message("The bingo already started. Teams and tiles are locked.", ephemeral=True)
            return None
        return ev

    # Function: tile_autocomplete
    # Purpose: The purpose of this function is to suggest tiles while someone is typing a command.
    # Inputs: i, current
    # Outputs: List of up to 25 choices
    async def tile_autocomplete(self, i: discord.Interaction, current: str):
        ev = db.current_event()
        if not ev:
            return []
        n = len(db.tiles(ev["id"]))
        out = [(f"{db.label(t, n)} {t['name']}", t["pos"]) for t in db.all_tiles(ev["id"])]
        out = [x for x in out if current.lower() in x[0].lower()]
        out.sort(key=lambda x: not x[0].lower().startswith(current.lower() + " "))   # typing H3 puts H3 first
        return [app_commands.Choice(name=name[:100], value=pos) for name, pos in out[:25]]

    # Function: team_autocomplete
    # Purpose: The purpose of this function is to suggest teams while someone is typing a command.
    # Inputs: i, current
    # Outputs: List of up to 25 choices
    async def team_autocomplete(self, i: discord.Interaction, current: str):
        ev = db.current_event() or db.last_event()
        if not ev:
            return []
        return [app_commands.Choice(name=t["name"][:100], value=t["name"][:100])
                for t in db.teams(ev["id"]) if current.lower() in t["name"].lower()][:25]

    # ---------------------------------------------------------- admin: setup
    # Function: create
    # Purpose: The purpose of this function is to run /bingo create, which sets up a new bingo with its channels
    #   and teams.
    # Inputs: i, name, teams, lockout, approval, make_channels, board_channel, drops_channel
    # Outputs: None
    @app_commands.command(name="create", description="(Admin) Set up a new bingo (makes its own channel category)")
    @app_commands.describe(name="Event name, e.g. '2026 Weekend Bingo'. Also the name of the channel category",
                           teams="Make this many teams right away (Team 1, Team 2… each a different color). "
                                 "Rename them later with /bingo rename",
                           lockout="Lockout bingo: the first team to finish a tile claims it, nobody else can",
                           approval="Drops only score after an admin approves the tile (default: yes)",
                           make_channels="Make a category with a scoreboard + per-team channels (default: yes)",
                           board_channel="Only if make_channels is off: where the board goes (default: here)",
                           drops_channel="Only if make_channels is off: where drops go")
    async def create(self, i: discord.Interaction, name: str, teams: app_commands.Range[int, 0, 10] = 0,
                     lockout: bool = False, approval: bool = True, make_channels: bool = True,
                     board_channel: discord.TextChannel | None = None, drops_channel: discord.TextChannel | None = None):
        if not await self._need_admin(i):
            return
        if db.current_event():
            return await i.response.send_message("A bingo is already set up or running. `/bingo end` it first.", ephemeral=True)
        await i.response.defer()
        if make_channels:
            try:
                cat, bch = await chans.create_space(i.guild, name, ADMINS_ROLE_ID)
            except discord.Forbidden:
                return await i.followup.send(PERM_HELP)
            eid = db.create_event(name, bch.id, i.user.id)
            db.set_event(eid, category_id=cat.id)
            await bch.send(f"🎯 **{name}** is being set up. The live board shows up here once it starts.")
            where = f"📁 **{cat.name}** with {bch.mention}"
        else:
            bch = board_channel or i.channel
            eid = db.create_event(name, bch.id, i.user.id)
            if drops_channel:
                db.set_event(eid, drops_channel_id=drops_channel.id)
            where = f"📋 Board: {bch.mention} · 📦 Drops: {(drops_channel or bch).mention}"
        db.set_event(eid, lockout=int(lockout), approval=int(approval))
        made = []
        for k in range(1, teams + 1):
            tid = db.set_team(eid, f"Team {k}", [], board.ORDER[(k - 1) % len(board.ORDER)])
            try:
                await self._team_space(db.get_event(eid), db.get_team(tid))
            except discord.Forbidden:
                await i.followup.send(PERM_HELP)
                break
            made.append(db.get_team(tid))
        lines = [f"🎯 **{name}** created{' · 🔒 **Lockout**' if lockout else ''}: {where}."]
        if made:
            lines.append("Teams: " + " · ".join(f"{badge(t)} **{t['name']}**"
                                               + (f" <#{t['chat_channel_id']}>" if t["chat_channel_id"] else "")
                                               for t in made))
            lines.append("Next: `/bingo rename` to name them (and pick colors/emoji), `/bingo addmember` or "
                         "`/bingo team` to fill them, `/bingo loadtiles` (sheet: `/bingo template`), then `/bingo start`.")
        else:
            lines.append("Next: `/bingo team` for each team, `/bingo loadtiles` (sheet: `/bingo template`) or "
                         "`/bingo addtile`, then `/bingo start`.")
        await i.followup.send("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())

    # Function: channels
    # Purpose: The purpose of this function is to run /bingo channels, which changes where the board and drops
    #   get posted.
    # Inputs: i, board_channel, drops_channel
    # Outputs: None
    @app_commands.command(name="channels", description="(Admin) Change where the board and drops get posted")
    async def channels(self, i: discord.Interaction, board_channel: discord.TextChannel | None = None,
                       drops_channel: discord.TextChannel | None = None):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        if board_channel:
            db.set_event(ev["id"], channel_id=board_channel.id, leaderboard_msg_id=None)
        if drops_channel:
            db.set_event(ev["id"], drops_channel_id=drops_channel.id)
        ev = db.get_event(ev["id"])
        await i.response.send_message(f"📋 Board: <#{ev['channel_id']}> · 📦 Drops: <#{ev['drops_channel_id'] or ev['channel_id']}>",
                                      ephemeral=True)
        if board_channel and ev["status"] != "setup":
            await self.refresh(ev, repost=True)

    # Function: linebonus
    # Purpose: The purpose of this function is to run /bingo linebonus, which sets the extra points for finishing a full
    #   row or column.
    # Inputs: i, points
    # Outputs: None
    @app_commands.command(name="linebonus", description="(Admin) Extra points for finishing a full row or column")
    @app_commands.describe(points="Points for each full row or column (0 turns it off)")
    async def linebonus(self, i: discord.Interaction, points: app_commands.Range[int, 0, 100000]):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        db.set_event(ev["id"], line_points=points)
        await i.response.send_message(f"🎯 A full row or column is now worth **{points}** extra points." if points
                                      else "Bonus points for rows and columns are off.")
        if ev["status"] == "active":
            await self.refresh(ev)

    # Function: template
    # Purpose: The purpose of this function is to run /bingo template, which sends the tile spreadsheet.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="template", description="Get the bingo tile sheet (CSV) to fill in for /bingo loadtiles")
    async def template(self, i: discord.Interaction):
        await i.response.send_message(
            "Fill this in (Excel or Google Sheets → save/download as **CSV**), then `/bingo loadtiles`.\n"
            "• **type**: `drop` (auto from Dink), `kc` (boss kills, auto), `xp` (whole team, auto), "
            "`set` (one of each item, admins approve each one), `manual` (admins approve)\n"
            "• **match**: item, boss or skill names separated by `|`. `*` = wildcard (`ahrim's *`), `any pet` = any pet. "
            "Leave blank for manual\n• **qty**: how many items / kills / XP (`5m` works) / approved submits needed (sets fill this in) · **points**: score\n"
            "• **type** can also be `bonus`: worth points but not on the board, like pets. Put its name in **code**, like P01\n"
            "• **source**: for drops, the boss it has to come from, separated by `|`. Leave blank if it can be from anywhere",
            file=discord.File(TEMPLATE, filename="bingo_tiles.csv"), ephemeral=True)

    # Function: _team_space
    # Purpose: The purpose of this function is to make or update a team's role and channels.
    # Inputs: ev, team
    # Outputs: A status line to add to the reply
    async def _team_space(self, ev, team) -> str:
        if not ev["category_id"]:
            return ""
        guild = self.bot.get_guild(GUILD.id) or (await self.bot.fetch_guild(GUILD.id))
        cat = guild.get_channel(ev["category_id"])
        if not cat:
            return "\n⚠️ The bingo's category is gone, so no team channels were made."
        idx = [t["id"] for t in db.teams(ev["id"])].index(team["id"])
        ids = await chans.team_space(guild, cat, ev["name"], team, board.rgb(team["color"], idx), ADMINS_ROLE_ID)
        db.set_team_fields(team["id"], **ids)
        return (f"\n🎭 <@&{ids['role_id']}> · 💬 <#{ids['chat_channel_id']}> · 📦 <#{ids['drops_channel_id']}> · "
                f"🔊 <#{ids['voice_channel_id']}>")

    # Function: _sync
    # Purpose: The purpose of this function is to give or take a team's role when its members change.
    # Inputs: ev, team_id, add, remove
    # Outputs: A warning if someone couldn't be updated, or empty text
    async def _sync(self, ev, team_id, add, remove) -> str:
        t = db.get_team(team_id)
        if not ev["category_id"] or not t["role_id"]:
            return ""
        guild = self.bot.get_guild(GUILD.id)
        failed = await chans.sync_roles(guild, t["role_id"], add, remove)
        return f"\n⚠️ Couldn't update the role for: {' '.join(f'<@{u}>' for u in failed)}" if failed else ""

    # Function: team
    # Purpose: The purpose of this function is to run /bingo team, which makes a team or replaces its members.
    # Inputs: i, name, members, color, drops_channel
    # Outputs: None
    @app_commands.command(name="team", description="(Admin) Create a team (or replace its members)")
    @app_commands.describe(name="Team name", members="@mention everyone on the team, separated by spaces",
                           color="Team color on the board + role (default: next free color)",
                           drops_channel="Only for bingos without their own category: a drops channel for this team")
    @app_commands.choices(color=COLORS)
    async def team(self, i: discord.Interaction, name: str, members: str,
                   color: app_commands.Choice[str] | None = None, drops_channel: discord.TextChannel | None = None):
        if not await self._need_admin(i) or not (ev := await self._need_event(i, setup_only=True)):
            return
        ids = list(dict.fromkeys(int(x) for x in re.findall(r"<@!?(\d+)>", members)))
        if not ids:
            return await i.response.send_message("@mention the members, e.g. `@Josh @Bob @Zezima`.", ephemeral=True)
        await i.response.defer()
        existing = db.team_by_name(ev["id"], name)
        old = db.members(existing["id"]) if existing else []
        # people moving here from another team lose that team's role
        moved = {u: t for t in db.teams(ev["id"]) if not existing or t["id"] != existing["id"]
                 for u in db.members(t["id"]) if u in ids}
        pick = color.value if color else None
        if not pick and not existing:
            used = {t["color"] for t in db.teams(ev["id"])}
            pick = next((c for c in board.ORDER if c not in used), None)
        tid = db.set_team(ev["id"], name, ids, pick, drops_channel.id if drops_channel else None)
        t = db.get_team(tid)
        try:
            extra = await self._team_space(ev, t)
            for u, other in moved.items():
                await self._sync(ev, other["id"], [], [u])
            extra += await self._sync(ev, tid, ids, [u for u in old if u not in ids])
        except discord.Forbidden:
            extra = "\n" + PERM_HELP
        t = db.get_team(tid)
        msg = f"✅ {badge(t)} **{t['name']}**: {' '.join(f'<@{u}>' for u in ids)}" + extra
        if t["drops_channel_id"] and not ev["category_id"]:
            msg += f"\n📦 Drops → <#{t['drops_channel_id']}>"
        no_rsn = [f"<@{u}>" for u in ids if not db.rsns_for(u)]
        if no_rsn:
            msg += f"\n⚠️ No RSN linked yet (Dink drops won't count until they `/rsn link`): {' '.join(no_rsn)}"
        await i.followup.send(msg, allowed_mentions=discord.AllowedMentions.none())

    # Function: addmember
    # Purpose: The purpose of this function is to run /bingo addmember, which adds one person to a team.
    # Inputs: i, team, member
    # Outputs: None
    @app_commands.command(name="addmember", description="(Admin) Add someone to a team (works mid-bingo too)")
    @app_commands.autocomplete(team=team_autocomplete)
    async def addmember(self, i: discord.Interaction, team: str, member: discord.Member):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        t = db.team_by_name(ev["id"], team)
        if not t:
            return await i.response.send_message("No team by that name.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        prev = db.team_for(ev["id"], member.id)
        db.add_member(ev["id"], t["id"], member.id)
        note = ""
        try:
            if prev and prev["id"] != t["id"]:
                note += await self._sync(ev, prev["id"], [], [member.id])
            note += await self._sync(ev, t["id"], [member.id], [])
        except discord.Forbidden:
            note = "\n" + PERM_HELP
        if not db.rsns_for(member.id):
            note += f"\n⚠️ {member.mention} has no RSN linked yet (`/rsn link`)."
        await i.followup.send(f"➕ {member.mention} → **{t['name']}**" + (f" (moved from {prev['name']})"
                              if prev and prev["id"] != t["id"] else "") + note)

    # Function: removemember
    # Purpose: The purpose of this function is to run /bingo removemember, which takes someone off their team.
    # Inputs: i, member
    # Outputs: None
    @app_commands.command(name="removemember", description="(Admin) Take someone off their team")
    async def removemember(self, i: discord.Interaction, member: discord.Member):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        t = db.team_for(ev["id"], member.id)
        if not t:
            return await i.response.send_message(f"{member.mention} isn't on a team.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        db.remove_member(t["id"], member.id)
        try:
            note = await self._sync(ev, t["id"], [], [member.id])
        except discord.Forbidden:
            note = "\n" + PERM_HELP
        await i.followup.send(f"➖ {member.mention} removed from **{t['name']}**. Their progress so far stays." + note)

    # Function: rename
    # Purpose: The purpose of this function is to run /bingo rename, which changes a team's name, color or
    #   emoji.
    # Inputs: i, team, new_name, color, emoji
    # Outputs: None
    @app_commands.command(name="rename", description="(Admin) Rename a team and/or change its color or emoji")
    @app_commands.autocomplete(team=team_autocomplete)
    @app_commands.describe(team="Team to change", new_name="New team name", color="New color (board + role)",
                           emoji="An emoji for the team (shows in standings + channel names). Type 'none' to remove")
    @app_commands.choices(color=COLORS)
    async def rename(self, i: discord.Interaction, team: str, new_name: str | None = None,
                     color: app_commands.Choice[str] | None = None, emoji: str | None = None):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        t = db.team_by_name(ev["id"], team)
        if not t:
            return await i.response.send_message("No team by that name.", ephemeral=True)
        if not (new_name or color or emoji):
            return await i.response.send_message("Give a new name, color or emoji.", ephemeral=True)
        if new_name and (other := db.team_by_name(ev["id"], new_name)) and other["id"] != t["id"]:
            return await i.response.send_message("Another team already has that name.", ephemeral=True)
        if emoji and emoji.strip().lower() != "none" and len(emoji.strip()) > 8:
            return await i.response.send_message("Use a single emoji (custom server emoji don't work in channel names).",
                                                 ephemeral=True)
        await i.response.defer()
        old = t["name"]
        fields = {}
        if new_name:
            fields["name"] = new_name.strip()[:60]
        if color:
            fields["color"] = color.value
        if emoji:
            fields["emoji"] = None if emoji.strip().lower() == "none" else emoji.strip()
        db.set_team_fields(t["id"], **fields)
        t = db.get_team(t["id"])
        note = ""
        if ev["category_id"]:
            idx = [x["id"] for x in db.teams(ev["id"])].index(t["id"])
            try:
                await chans.rename_team_space(i.guild, ev["name"], t, board.rgb(t["color"], idx))
            except discord.Forbidden:
                note = "\n" + PERM_HELP
        changed = [f"**{old}** → **{t['name']}**" if t["name"] != old else f"**{t['name']}**"]
        if color:
            changed.append(f"color {color.name}")
        if emoji:
            changed.append("emoji removed" if not t["emoji"] else f"emoji {t['emoji']}")
        await i.followup.send(f"✏️ {badge(t)} " + " · ".join(changed) + note)
        if ev["status"] != "setup":
            await self.refresh(ev)

    # Function: archive
    # Purpose: The purpose of this function is to run /bingo archive, which makes the last bingo's channels
    #   read-only.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="archive", description="(Admin) Archive the last bingo's channels (read-only, kept for history)")
    async def archive(self, i: discord.Interaction):
        if not await self._need_admin(i):
            return
        ev = db.last_event()
        if not ev or not ev["category_id"]:
            return await i.response.send_message("The last bingo doesn't have its own channels.", ephemeral=True)
        if ev["status"] != "ended":
            return await i.response.send_message("`/bingo end` it first.", ephemeral=True)
        cat = i.guild.get_channel(ev["category_id"])
        if not cat:
            return await i.response.send_message("Its category is already gone.", ephemeral=True)
        await i.response.defer()
        try:
            kept = await chans.archive_space(i.guild, cat, ev["name"], db.teams(ev["id"]))
        except discord.Forbidden:
            return await i.followup.send(PERM_HELP)
        await i.followup.send(f"📦 **{ev['name']}** archived: {kept} channels kept read-only, voice channels removed, "
                              "moved to the bottom. `/bingo teardown` deletes it for good.")

    # Function: removeteam
    # Purpose: The purpose of this function is to run /bingo removeteam, which deletes a team with its role and
    #   channels.
    # Inputs: i, name
    # Outputs: None
    @app_commands.command(name="removeteam", description="(Admin) Delete a team (and its role + channels)")
    @app_commands.autocomplete(name=team_autocomplete)
    async def removeteam(self, i: discord.Interaction, name: str):
        if not await self._need_admin(i) or not (ev := await self._need_event(i, setup_only=True)):
            return
        t = db.team_by_name(ev["id"], name)
        if not t:
            return await i.response.send_message("No team by that name.", ephemeral=True)
        await i.response.defer()
        if ev["category_id"]:
            await chans.delete_team_space(i.guild, t)
        db.delete_team(t["id"])
        await i.followup.send(f"🗑️ Removed **{t['name']}**.")

    # Function: teardown
    # Purpose: The purpose of this function is to run /bingo teardown, which deletes the last bingo's channels
    #   and roles for good.
    # Inputs: i, confirm
    # Outputs: None
    @app_commands.command(name="teardown", description="(Admin) Delete the last bingo's category, channels and team roles")
    @app_commands.describe(confirm="Type DELETE to confirm. Channel history is gone for good.")
    async def teardown(self, i: discord.Interaction, confirm: str):
        if not await self._need_admin(i):
            return
        ev = db.last_event()
        if not ev or not ev["category_id"]:
            return await i.response.send_message("The last bingo doesn't have its own channels.", ephemeral=True)
        if ev["status"] != "ended":
            return await i.response.send_message("`/bingo end` it first.", ephemeral=True)
        if confirm.strip() != "DELETE":
            return await i.response.send_message("Type `DELETE` in `confirm` to go through with it.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        for t in db.teams(ev["id"]):
            await chans.delete_team_space(i.guild, t)
        cat = i.guild.get_channel(ev["category_id"])
        if cat:
            for ch in list(cat.channels):
                try:
                    await ch.delete(reason="Bingo teardown")
                except discord.HTTPException:
                    pass
            await cat.delete(reason="Bingo teardown")
        db.set_event(ev["id"], category_id=None)
        await i.followup.send(f"🧹 **{ev['name']}** channels and roles deleted. Results stay in the bot's database.")

    # Function: addtile
    # Purpose: The purpose of this function is to run /bingo addtile, which adds one tile.
    # Inputs: i, name, type, match, qty, points, source
    # Outputs: None
    @app_commands.command(name="addtile", description="(Admin) Add one tile to the board")
    @app_commands.describe(
        name="What shows on the board, e.g. 'Any Zulrah unique'",
        type="How it's tracked",
        match="Drop: item names, comma-separated, * works (e.g. 'tanzanite fang, magic fang, serpentine visage'). "
              "KC: boss name. XP: skill. Manual: blank",
        qty="How many items / kills / XP / approved submits are needed (default 1)",
        points="Points for completing it (default 1)",
        source="Drop: boss it has to come from, comma-separated (blank = anywhere)")
    @app_commands.choices(type=TYPES)
    async def addtile(self, i: discord.Interaction, name: str, type: app_commands.Choice[str], match: str = "",
                      qty: app_commands.Range[int, 1, MOST] = 1, points: app_commands.Range[int, 0, 1000] = 1,
                      source: str = ""):
        if not await self._need_admin(i) or not (ev := await self._need_event(i, setup_only=True)):
            return
        parts = [m for m in match.split(",") if m.strip()]
        if problem := bad_tile(type.value, parts):
            return await i.response.send_message(problem, ephemeral=True)
        pos = db.add_tile(ev["id"], name, type.value, parts, len(parts) if type.value == "set" else qty, points,
                          source.split(","))
        await i.response.send_message(tile_line(db.tile_by_pos(ev["id"], pos)))

    # Function: loadtiles
    # Purpose: The purpose of this function is to run /bingo loadtiles, which adds all the tiles from a CSV
    #   file.
    # Inputs: i, file
    # Outputs: None
    @app_commands.command(name="loadtiles", description="(Admin) Load all tiles from a CSV file (adds to the board)")
    @app_commands.describe(file="CSV with columns: name,type,match,qty,points,source  (split names with | )")
    async def loadtiles(self, i: discord.Interaction, file: discord.Attachment):
        if not await self._need_admin(i) or not (ev := await self._need_event(i, setup_only=True)):
            return
        await i.response.defer()
        try:
            text = (await file.read()).decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(text)))
        except Exception as e:
            return await i.followup.send(f"Couldn't read that CSV: `{e}`")
        added, bad = 0, []
        for n, r in enumerate(rows, start=2):
            r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
            t = (r.get("type") or "drop").lower()
            bonus, t = t == "bonus", "drop" if t == "bonus" else t   # a bonus is a drop that isn't on the board
            parts = [m for m in (r.get("match") or "").split("|") if m.strip()]
            if not r.get("name") or t not in ("drop", "kc", "xp", "set", "manual") or bad_tile(t, parts):
                bad.append(str(n))
                continue
            try:
                db.add_tile(ev["id"], r["name"], t, parts, len(parts) if t == "set" else amount(r.get("qty") or "1"),
                            int(r.get("points") or 1), (r.get("source") or "").split("|"), bonus,
                            r.get("code") or "")
                added += 1
            except ValueError:
                bad.append(str(n))
        msg = f"✅ Added {added} tile(s)."
        if bad:
            msg += f" Skipped line(s) {', '.join(bad)} (missing name/match, a wrong skill or a bad number)."
        await i.followup.send(msg)

    # Function: removetile
    # Purpose: The purpose of this function is to run /bingo removetile, which takes a tile off the board.
    # Inputs: i, tile
    # Outputs: None
    @app_commands.command(name="removetile", description="(Admin) Remove a tile")
    @app_commands.autocomplete(tile=tile_autocomplete)
    async def removetile(self, i: discord.Interaction, tile: int):
        if not await self._need_admin(i) or not (ev := await self._need_event(i, setup_only=True)):
            return
        ok = db.remove_tile(ev["id"], tile)
        await i.response.send_message("🗑️ Removed that tile." if ok else "No tile with that number.", ephemeral=not ok)

    # Function: tiles
    # Purpose: The purpose of this function is to run /bingo tiles, which lists the tiles and teams.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="tiles", description="List the tiles and how each one is tracked")
    async def tiles(self, i: discord.Interaction):
        ev = db.current_event() or db.last_event()
        if not ev:
            return await i.response.send_message("No bingo yet.", ephemeral=True)
        tl = db.all_tiles(ev["id"])
        e = discord.Embed(title=f"🎯 {ev['name']}: tiles", color=BLUE,
                          description="\n".join(tile_line(t) for t in tl)[:4000] or "No tiles yet.")
        e.add_field(name="Teams", value="\n".join(
            f"**{t['name']}**: {' '.join(f'<@{u}>' for u in db.members(t['id']))}" for t in db.teams(ev["id"]))[:1024]
            or "None yet", inline=False)
        await i.response.send_message(embed=e, ephemeral=True)

    # ---------------------------------------------------------- admin: run
    # Function: start
    # Purpose: The purpose of this function is to run /bingo start, which makes drops start counting.
    # Inputs: i, password
    # Outputs: None
    @app_commands.command(name="start", description="(Admin) Start the bingo: drops start counting now")
    @app_commands.describe(password="Everybody puts this in the Clan Events plugin so it shows in their screenshots")
    async def start(self, i: discord.Interaction, password: app_commands.Range[str, 1, 40] | None = None):
        if not await self._need_admin(i) or not (ev := await self._need_event(i, setup_only=True)):
            return
        if not db.teams(ev["id"]) or not db.tiles(ev["id"]):
            return await i.response.send_message("Add at least one team and one tile first.", ephemeral=True)
        db.set_event(ev["id"], status="active", started_at=db.now(), password=password)
        await i.response.send_message(f"🟢 **{ev['name']}** is live! Drops count from now on.")
        code = f"\n🔑 Password: **{password}**. Put it in the Clan Events plugin so it's in your screenshots." if password else ""
        await self.refresh(db.current_event(), repost=True, note=f"🟢 **{ev['name']}** has started. Good luck!{code}")
        for t in db.teams(ev["id"]):
            ch = self.bot.get_channel(t["chat_channel_id"]) if t["chat_channel_id"] else None
            if ch:
                await self._post(ch, f"🟢 <@&{t['role_id']}> **{ev['name']}** has started! Your drops post in "
                                     f"<#{t['drops_channel_id']}>, the board is in <#{ev['channel_id']}>. Good luck!{code}")
        if any(t["type"] == "xp" for t in db.tiles(ev["id"])):
            failed = await self.bot.get_cog("Xp").check(db.get_event(ev["id"]))
            await i.followup.send(("⚠️ I couldn't get the starting XP for these yet, I'll keep trying: " + ", ".join(failed))[:2000]
                                  if failed else "✅ Got everybody's starting XP.", ephemeral=True)

    # Function: check
    # Purpose: The purpose of this function is to run /bingo check, which lists anything that needs fixing before you
    #   start.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="check", description="(Admin) See if anything needs fixing before you start")
    async def check(self, i: discord.Interaction):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        from cogs import dink
        tm, tl, me = db.teams(ev["id"]), db.tiles(ev["id"]), i.guild.me
        on_team = [u for t in tm for u in db.members(t["id"])]
        no_rsn = [u for u in on_team if not db.rsns_for(u)]
        cols, rows = db.grid(len(tl))
        bad = [
            (not tm, "There are no teams yet."),
            (not tl, "There are no tiles yet."),
            (any(not db.members(t["id"]) for t in tm),
             "Nobody is on: " + ", ".join(t["name"] for t in tm if not db.members(t["id"]))),
            (no_rsn, "No RuneScape name linked, so their drops won't count: " + " ".join(f"<@{u}>" for u in no_rsn)),
            (tl and cols * rows != len(tl), f"{len(tl)} tiles leaves empty spots on a {cols}x{rows} board."),
            (not dink.SECRET, "The Dink receiver is off, so no drops will come in. Set DINK_SECRET in .env."),
            (not self.board_channel(ev), "I can't see the board channel."),
            (not (me.guild_permissions.manage_channels and me.guild_permissions.manage_roles), PERM_HELP),
        ]
        problems = [text for is_bad, text in bad if is_bad]
        await i.response.send_message(("**Fix these first:**\n" + "\n".join(f"❌ {p}" for p in problems))[:2000] if problems
                                      else f"✅ Good to go. {len(tm)} teams, {len(on_team)} players, {len(tl)} tiles." + (
                                          "\nThere are XP tiles, so have everybody log out and back in right before you "
                                          "start." if any(t["type"] == "xp" for t in tl) else ""),
                                      ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    # Function: end
    # Purpose: The purpose of this function is to run /bingo end, which ends the bingo and posts the final board. If
    #   drops need approval, the first time only stops new drops. Players get an hour to send in late proof, and
    #   running it again posts the final board.
    # Inputs: i, skip_waiting
    # Outputs: None
    @app_commands.command(name="end", description="(Admin) End the bingo. Run it again after the final checks to post the winner")
    @app_commands.describe(skip_waiting="Finish even if things still need approval. They won't count")
    async def end(self, i: discord.Interaction, skip_waiting: bool = False):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        await i.response.defer(ephemeral=True)
        if ev["status"] == "active" and any(t["type"] == "xp" for t in db.tiles(ev["id"])):
            await self.bot.get_cog("Xp").check(ev)   # one last look at everybody's XP
        if ev["status"] == "active" and ev["approval"]:
            db.set_event(ev["id"], status="checking", ended_at=db.now())
            ev = db.get_event(ev["id"])
            late = f"<t:{db.unix(ev['ended_at']) + LATE}:t>"
            await self.refresh(ev, repost=True, note=f"🏁 **{ev['name']}** is over! You have until {late} to send in proof with "
                               "`/bingo submit`. The winner gets posted after the admins finish checking.")
            return await i.followup.send(f"🏁 Drops stopped counting. Proof can come in until {late}. See what's left with "
                                         "`/waiting`, then run `/bingo end` again to post the winner.", ephemeral=True)
        placed = await self.settle(ev["id"], ending=True) if ev["status"] in db.LIVE else 0
        if ev["status"] == "checking" and not skip_waiting:
            left, late = len(db.waiting_reviews(ev["id"])), db.unix(ev["ended_at"]) + LATE
            if left or time.time() < late:
                return await i.followup.send(
                    "Not yet. " + (f"**{left}** thing(s) still need approval, see `/waiting`. " if left else "")
                    + (f"Players can send in proof until <t:{late}:t>. " if time.time() < late else "")
                    + "To finish anyway, turn on `skip_waiting`.", ephemeral=True)
        db.set_event(ev["id"], status="ended", ended_at=ev["ended_at"] or db.now())
        tossed = db.expire_submissions(ev["id"])   # nothing waiting carries over to the next bingo
        ev = db.get_event(ev["id"])
        rows = self.team_rows(ev)
        await i.followup.send(f"🏁 **{ev['name']}** has ended." + (
            f" {tossed} screenshot(s) nobody reviewed were thrown out." if tossed else "") + (
            f" {placed} drop(s) nobody picked a tile for went on the one worth the most." if placed else ""), ephemeral=True)
        winner = f"🏆 **{rows[0]['name']}** wins **{ev['name']}**!" if rows else None
        await self.refresh(ev, repost=True, note=winner)
        if ev["category_id"]:
            await chans.lock_team_chats(i.guild, db.teams(ev["id"]))

    # Function: adjust
    # Purpose: The purpose of this function is to run /bingo adjust, which lets an admin add progress by hand.
    # Inputs: i, team, tile, qty, note
    # Outputs: None
    @app_commands.command(name="adjust", description="(Admin) Manually add progress to a team's tile")
    @app_commands.autocomplete(team=team_autocomplete, tile=tile_autocomplete)
    @app_commands.describe(qty="Amount to add (use /bingo undo to take something back)",
                           note="Why. For a set tile, put which item it is")
    async def adjust(self, i: discord.Interaction, team: str, tile: int, qty: app_commands.Range[int, 1, MOST] = 1,
                     note: str = "admin adjustment"):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        t, ti = db.team_by_name(ev["id"], team), db.tile_by_pos(ev["id"], tile)
        if not t or not ti:
            return await i.response.send_message("Unknown team or tile.", ephemeral=True)
        if ti["type"] == "set":
            qty, left = 1, db.parts_left(ev["id"], t["id"], ti)
            note = next((p for p in left if db.plain(p) == db.plain(note)), None)
            if not note:
                return await i.response.send_message(
                    f"Put which item it is in `note`. They still need: {', '.join(left) or 'nothing'}", ephemeral=True)
        await i.response.send_message(f"✍️ Added {qty} to **{t['name']}** {db.label(ti)}.", ephemeral=True)
        await self.record(ev, t["id"], ti, i.user.id, None, note, qty, "admin")

    # Function: log_cmd
    # Purpose: The purpose of this function is to run /bingo log, which shows the last 20 progress entries.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="log", description="(Admin) Recent progress entries, with IDs for /bingo undo")
    async def log_cmd(self, i: discord.Interaction):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        rows = db.recent_progress(ev["id"], 20)
        text = "\n".join(f"`{r['id']}` {r['team']} {db.label(r)} · {r['item']} ×{r['qty']} · {r['rsn'] or ''} "
                         f"{'<@' + str(r['discord_id']) + '>' if r['discord_id'] else ''} · {r['via']}" for r in rows)
        await i.response.send_message(text[:2000] or "Nothing yet.", ephemeral=True,
                                      allowed_mentions=discord.AllowedMentions.none())

    # Function: undo
    # Purpose: The purpose of this function is to run /bingo undo, which takes back a progress entry.
    # Inputs: i, entry_id
    # Outputs: None
    @app_commands.command(name="undo", description="(Admin) Remove a progress entry (get the ID from /bingo log)")
    async def undo(self, i: discord.Interaction, entry_id: int):
        if not await self._need_admin(i) or not (ev := await self._need_event(i)):
            return
        row = db.undo_progress(entry_id)
        if not row:
            return await i.response.send_message("No such entry (or already undone).", ephemeral=True)
        await i.response.send_message(f"↩️ Undid entry `{entry_id}` ({row['item']} ×{row['qty']}).", ephemeral=True)
        await self.refresh(ev)

    # ---------------------------------------------------------- everyone
    # Function: board_cmd
    # Purpose: The purpose of this function is to run /bingo board, which shows a team's board.
    # Inputs: i, team
    # Outputs: None
    @app_commands.command(name="board", description="Show a team's board (yours by default)")
    @app_commands.autocomplete(team=team_autocomplete)
    async def board_cmd(self, i: discord.Interaction, team: str | None = None):
        ev = db.current_event() or db.last_event()
        if not ev:
            return await i.response.send_message("No bingo yet.", ephemeral=True)
        t = db.team_by_name(ev["id"], team) if team else db.team_for(ev["id"], i.user.id)
        if not t:
            return await i.response.send_message("Pick a team (you're not on one).", ephemeral=True)
        await i.response.send_message(file=self.board_file(ev, t), ephemeral=True)

    # Function: standings
    # Purpose: The purpose of this function is to run /bingo standings, which shows who's winning.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="standings", description="Team standings")
    async def standings(self, i: discord.Interaction):
        ev = db.current_event() or db.last_event()
        if not ev:
            return await i.response.send_message("No bingo yet.", ephemeral=True)
        rows = self.team_rows(ev)
        e = self.standings_embed(ev, rows)
        e.set_image(url="attachment://board.jpg")
        await i.response.send_message(embed=e, file=self.shared_file(ev, rows), ephemeral=True)

    # Function: xp_cmd
    # Purpose: The purpose of this function is to run /bingo xp, which shows your team's XP tiles and who did what.
    # Inputs: i, team
    # Outputs: None
    @app_commands.command(name="xp", description="See your team's XP tiles and who gained what")
    @app_commands.autocomplete(team=team_autocomplete)
    async def xp_cmd(self, i: discord.Interaction, team: str | None = None):
        ev = db.current_event() or db.last_event()
        t = ev and (db.team_by_name(ev["id"], team) if team else db.team_for(ev["id"], i.user.id))
        if not t:
            return await i.response.send_message("Pick a team (you're not on one).", ephemeral=True)
        counts = db.team_counts(ev["id"], t["id"])
        lines = [f"**{db.label(ti)} {ti['name']}**: {xp.short(min(counts.get(ti['id'], 0), ti['qty']))}/{xp.short(ti['qty'])}\n"
                 + (self.xp_people(ev, t["id"], ti) or "Nothing yet") for ti in db.tiles(ev["id"]) if ti["type"] == "xp"]
        e = discord.Embed(title=f"{t['name']}: XP tiles", color=BLUE,
                          description="\n\n".join(lines)[:4000] or "This board has no XP tiles.")
        e.set_footer(text="Updates within about 20 minutes of logging out, or right away when you log in with Dink")
        await i.response.send_message(embed=e, ephemeral=True)

    # Function: part_autocomplete
    # Purpose: The purpose of this function is to suggest the items your team still needs for a set tile.
    # Inputs: i, current
    # Outputs: List of up to 25 choices
    async def part_autocomplete(self, i: discord.Interaction, current: str):
        ev, pos = db.current_event(), i.namespace.tile
        team = db.team_for(ev["id"], i.user.id) if ev else None
        ti = db.tile_by_pos(ev["id"], pos) if team and isinstance(pos, int) else None
        if not ti or ti["type"] != "set":
            return []
        return [app_commands.Choice(name=p[:100], value=p[:100]) for p in db.parts_left(ev["id"], team["id"], ti)
                if current.lower() in p][:25]

    # Function: submit
    # Purpose: The purpose of this function is to run /bingo submit, which sends a screenshot to the admins for
    #   review.
    # Inputs: i, tile, proof, qty, note, part
    # Outputs: None
    @app_commands.command(name="submit", description="Submit something Dink can't see (mobile drop, dry streak…)")
    @app_commands.autocomplete(tile=tile_autocomplete, part=part_autocomplete)
    @app_commands.describe(tile="Which tile", proof="Screenshot", qty="How much it counts for (default 1)",
                           note="Anything admins should know", part="For set tiles: which item this is")
    async def submit(self, i: discord.Interaction, tile: int, proof: discord.Attachment,
                     qty: app_commands.Range[int, 1, MOST] = 1, note: str = "", part: str = ""):
        ev = db.current_event()
        if not ev or ev["status"] not in db.LIVE:
            return await i.response.send_message("No bingo is running right now.", ephemeral=True)
        over = db.unix(ev["ended_at"]) if ev["status"] == "checking" else None
        if over and time.time() > over + LATE:
            return await i.response.send_message("It's been more than an hour since the bingo ended, so it's too late for "
                                                 "new proof.", ephemeral=True)
        team = db.team_for(ev["id"], i.user.id)
        ti = db.tile_by_pos(ev["id"], tile)
        if not team or not ti:
            return await i.response.send_message("You're not on a team, or that tile doesn't exist.", ephemeral=True)
        if not db.open_tiles(ev["id"], team["id"], [ti["id"]]):
            return await i.response.send_message("Your team already has everything for that one.", ephemeral=True)
        if ti["type"] == "set":
            qty, left = 1, db.parts_left(ev["id"], team["id"], ti)
            part = next((p for p in left if db.plain(p) == db.plain(part)), None)
            if not part:
                return await i.response.send_message(
                    f"This tile needs one of each, so put which item it is in `part`. Your team still needs: "
                    f"{', '.join(left) or 'nothing'}", ephemeral=True)
        else:
            part = None
        ch = self.drops_channel(ev, team)
        if not ch:
            return await i.response.send_message("Bingo channel not found.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        data = await proof.read()
        digest = hashlib.sha256(data).hexdigest()
        if db.same_picture(ev["id"], digest):
            return await i.followup.send("That exact screenshot was already submitted.", ephemeral=True)
        f = discord.File(io.BytesIO(data), filename=proof.filename)
        already = db.recent_drop(ev["id"], ti, i.user.id)
        sid = db.add_submission(ev["id"], team["id"], ti["id"], i.user.id, qty, note, None, digest, part)
        e = discord.Embed(title=f"📝 Submission: {db.label(ti)} {ti['name']}"[:256], color=BLUE,
                          description=f"{i.user.mention} for **{team['name']}** · "
                          + (f"**{part}**" if part else f"counts ×{qty}") + (f"\n> {note}" if note else ""))
        if already:
            e.add_field(name="⚠️ Might be a repeat", value=f"Dink already counted **{already['item']}** for them on "
                        f"{db.label(db.tile_by_id(already['tile_id']))} <t:{db.unix(already['at'])}:R>.", inline=False)
        if over:
            e.add_field(name="⏰ Sent after the bingo ended", value=f"The drop has to be from before <t:{over}:f>.", inline=False)
        if ev["password"]:
            e.add_field(name="🔑 Password to look for", value=ev["password"], inline=False)
        e.set_image(url=f"attachment://{f.filename}")
        admins = f"<@&{ADMINS_ROLE_ID}>" if ADMINS_ROLE_ID else ""
        msg = await ch.send(content=admins or None, embed=e, file=f, view=review_view(sid))
        db.set_link("submissions", sid, msg.jump_url)
        await asyncio.to_thread(shots.save, msg.jump_url, data)
        if msg.embeds and msg.embeds[0].image and msg.embeds[0].image.url:
            with db.conn() as c:
                c.execute("UPDATE submissions SET proof_url=? WHERE id=?", (msg.embeds[0].image.url, sid))
        await i.followup.send("✅ Sent to the admins for review.", ephemeral=True)


# ------------------------------------------------------------------ /waiting (its own command, /bingo is full at 25)
class Waiting(commands.Cog):
    # Function: waiting
    # Purpose: The purpose of this function is to run /waiting, which lists everything admins still have to approve.
    # Inputs: i
    # Outputs: None
    @app_commands.command(name="waiting", description="(Admin) Everything that still needs approval")
    @app_commands.guilds(GUILD)
    async def waiting(self, i: discord.Interaction):
        if not is_admin(i.user):
            return await i.response.send_message("Admins only.", ephemeral=True)
        ev = db.current_event()
        rows = db.waiting_reviews(ev["id"]) if ev else []
        names, tiles = {}, {}
        if rows:
            names, n = {t["id"]: t["name"] for t in db.teams(ev["id"])}, len(db.tiles(ev["id"]))
            tiles = {t["id"]: f"{db.label(t, n)} {t['name']}" for t in db.all_tiles(ev["id"])}
        text = ""
        for shown, r in enumerate(rows):
            line = f"• {names.get(r['team_id'])}: " + (f"[{tiles[r['tile_id']]}]({r['link']})" if r["link"] else tiles[r["tile_id"]]) \
                   + f" <t:{db.unix(r['at'])}:R>\n"
            if len(text + line) > 1850:
                text += f"...and {len(rows) - shown} more"
                break
            text += line
        picks = len(db.waiting_picks(ev["id"])) if ev else 0
        if picks:
            text += f"\n{picks} drop(s) are waiting on a player to pick a tile."
        await i.response.send_message(text or "Nothing's waiting.", ephemeral=True)


# ------------------------------------------------------------------ /rsn
@app_commands.guilds(GUILD)
class RSN(commands.GroupCog, group_name="rsn", group_description="Link your RuneScape name"):
    # Function: __init__
    # Purpose: The purpose of this function is to save the bot so the commands can use it.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot):
        self.bot = bot

    # Function: link
    # Purpose: The purpose of this function is to run /rsn link, which links a RuneScape name to a Discord user.
    # Inputs: i, rsn, member
    # Outputs: None
    @app_commands.command(name="link", description="Link your RSN so Dink drops count for you")
    @app_commands.describe(rsn="Your in-game name (add alts one at a time)", member="(Admin) link someone else")
    async def link(self, i: discord.Interaction, rsn: str, member: discord.Member | None = None):
        target = member or i.user
        if member and member != i.user and not is_admin(i.user):
            return await i.response.send_message("Only admins can link someone else.", ephemeral=True)
        if not re.fullmatch(r"[A-Za-z0-9 _\-]{1,12}", rsn.strip()):
            return await i.response.send_message("That isn't a valid RSN (1-12 letters, numbers, spaces, - or _).", ephemeral=True)
        owner = db.discord_for(rsn)
        if owner and owner != target.id and not is_admin(i.user):
            return await i.response.send_message("That RSN is linked to someone else. Ask an admin.", ephemeral=True)
        db.link_rsn(target.id, rsn)
        await i.response.send_message(f"🔗 **{rsn.strip()}** → {target.mention}", ephemeral=True)

    # Function: setup_cmd
    # Purpose: The purpose of this function is to run /rsn setup, which gives somebody their own link to paste into Dink.
    # Inputs: i, new
    # Outputs: None
    @app_commands.command(name="setup", description="Get your own link that sets Dink up for you")
    @app_commands.describe(new="Make a new link and turn the old one off (if somebody else saw yours)")
    async def setup_cmd(self, i: discord.Interaction, new: bool = False):
        from cogs import dink
        names = db.rsns_for(i.user.id)
        if not names:
            return await i.response.send_message("Do `/rsn link` with your in-game name first.", ephemeral=True)
        link = dink.setup_link(i.user.id, new)
        if not link:
            return await i.response.send_message("Personal links aren't set up yet. An admin needs to set DINK_SECRET and "
                                                 "DINK_PUBLIC_URL in .env.", ephemeral=True)
        await i.response.send_message(
            f"This link is only for you, so don't share it:\n```{link}```"
            "1. Get the **Dink** plugin in RuneLite and open its settings\n"
            "2. Open **Advanced** and paste the link into **Dynamic Config URL**\n"
            "3. Log out and back in\n"
            f"It works for: **{', '.join(names)}**. You only have to do this once.", ephemeral=True)

    # Function: unlink
    # Purpose: The purpose of this function is to run /rsn unlink, which removes a linked name.
    # Inputs: i, rsn
    # Outputs: None
    @app_commands.command(name="unlink", description="Unlink an RSN")
    async def unlink(self, i: discord.Interaction, rsn: str):
        owner = db.discord_for(rsn)
        if not owner:
            return await i.response.send_message("That RSN isn't linked.", ephemeral=True)
        if owner != i.user.id and not is_admin(i.user):
            return await i.response.send_message("That's not your RSN.", ephemeral=True)
        db.unlink_rsn(rsn)
        await i.response.send_message(f"Unlinked **{rsn}**.", ephemeral=True)

    # Function: show
    # Purpose: The purpose of this function is to run /rsn show, which lists someone's linked names.
    # Inputs: i, member
    # Outputs: None
    @app_commands.command(name="show", description="Show the RSNs linked to you (or someone else)")
    async def show(self, i: discord.Interaction, member: discord.Member | None = None):
        target = member or i.user
        names = db.rsns_for(target.id)
        await i.response.send_message(f"{target.mention}: {', '.join(names) if names else 'no RSN linked'}",
                                      ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


# Function: setup
# Purpose: The purpose of this function is to set up the database and add the bingo and RSN commands to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    db.init()
    shots.init()
    bot.add_dynamic_items(ReviewButton, TileButton, PickButton)
    await bot.add_cog(Bingo(bot))
    await bot.add_cog(RSN(bot))
    await bot.add_cog(Waiting(bot))
