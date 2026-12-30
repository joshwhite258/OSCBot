# Dink Receiver
# Josh White
# Last Edited: 12/30/2026
# Purpose: Receives drops from the Dink RuneLite plugin and turns them into bingo progress and drop posts.
# Notes: Everybody gets their own link from /rsn setup. Dink reads its settings from <address>/setup/<token>, and those
#   settings point it at <address>/dink/<token>. The old shared link, /dink/<DINK_SECRET>, still works. Dink sends
#   JSON, or a form with the JSON in "payload_json" and the screenshot in "file".

import asyncio
import io
import json
import logging
import os
import secrets

import discord
from aiohttp import web
from discord.ext import commands

from services import banter
from services import bingo_db as db
from services import shots, xp

log = logging.getLogger("oscbot.dink")
SECRET = os.getenv("DINK_SECRET", "").strip()
PUBLIC_URL = os.getenv("DINK_PUBLIC_URL", "").strip().rstrip("/")
PORT = int(os.getenv("DINK_PORT", "8080") or 8080)
DROPS_CHANNEL_ID = int(os.getenv("DROPS_CHANNEL_ID", "0") or 0)
MIN_VALUE = int(os.getenv("DROP_MIN_VALUE", "1000000") or 0)


# Function: gp
# Purpose: The purpose of this function is to shorten a gold amount, like 1500000 to 1.5M.
# Inputs: n
# Outputs: The shortened amount as text
def gp(n: int) -> str:
    return f"{n / 1e9:.2f}B" if n >= 1e9 else f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e3 else str(n)


# Function: setup_link
# Purpose: The purpose of this function is to get somebody's personal link to paste into Dink.
# Inputs: discord_id, new (True throws their old link out)
# Outputs: The link, or None if links aren't set up in .env
def setup_link(discord_id: int, new: bool = False) -> str | None:
    return f"{PUBLIC_URL}/setup/{db.dink_token(discord_id, new)}" if PUBLIC_URL and SECRET else None


# Function: dink_settings
# Purpose: The purpose of this function is to make the settings Dink loads from a personal link. Every drop gets sent,
#   but cheap ones only come with a screenshot if they're on the bingo board.
# Inputs: token
# Outputs: Dictionary of Dink settings
def dink_settings(token: str) -> dict:
    url, ev = f"{PUBLIC_URL}/dink/{token}", db.current_event()
    out = {"discordWebhook": url, "metadataWebhook": url, "lootEnabled": True, "lootSendImage": True,
           "minLootValue": 0, "lootImageMinValue": 100_000, "petEnabled": True, "petSendImage": True,
           "killCountEnabled": True, "killCountInterval": 1, "killCountSendImage": False,
           "deathEnabled": True, "deathSendImage": False}
    if ev and ev["status"] in ("setup", "active"):   # Dink only checks every few hours, so send it before the start
        items = sorted({p for t in db.all_tiles(ev["id"]) if t["type"] == "drop" for p in db.patterns(t) if p != "any pet"})
        out["lootItemAllowlist"] = "\n".join(items)
    return out


class Dink(commands.Cog):
    # Function: __init__
    # Purpose: The purpose of this function is to save the bot and a spot for the web server.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.runner: web.AppRunner | None = None
        self.tasks: set[asyncio.Task] = set()

    # Function: cog_load
    # Purpose: The purpose of this function is to start the web server that Dink sends drops to.
    # Inputs: None
    # Outputs: None
    async def cog_load(self):
        if not SECRET:
            log.warning("DINK_SECRET not set: drop receiver is off")
            return
        app = web.Application(client_max_size=12 * 1024 * 1024)
        app.router.add_post("/dink/{token}", self.handle)
        app.router.add_get("/setup/{token}", self.settings)
        app.router.add_get("/health", lambda r: web.Response(text="ok"))
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "0.0.0.0", PORT).start()
        log.info("Dink receiver listening on :%s/dink/<secret>", PORT)

    # Function: cog_unload
    # Purpose: The purpose of this function is to shut the web server down.
    # Inputs: None
    # Outputs: None
    async def cog_unload(self):
        if self.runner:
            await self.runner.cleanup()

    # ------------------------------------------------------------------ http
    # Function: settings
    # Purpose: The purpose of this function is to answer Dink when it loads its settings from a personal link.
    # Inputs: request
    # Outputs: A web response with the settings, or 404 if the link isn't real
    async def settings(self, request: web.Request) -> web.Response:
        token = request.match_info["token"]
        if not PUBLIC_URL or not db.token_owner(token):
            return web.json_response({}, status=404)
        return web.json_response(dink_settings(token))

    # Function: handle
    # Purpose: The purpose of this function is to read a request from Dink and pull out the data and screenshot.
    # Inputs: request
    # Outputs: A web response, 204 if it was read fine, 400 if it wasn't or 404 if the link isn't real
    async def handle(self, request: web.Request) -> web.Response:
        token = request.match_info["token"]
        shared = secrets.compare_digest(token.encode(), SECRET.encode())
        owner = None if shared else db.token_owner(token, used=True)
        if not shared and not owner:
            return web.Response(status=404)
        payload, image, img_name = None, None, "drop.png"
        try:
            if request.content_type.startswith("multipart/"):
                reader = await request.multipart()
                async for part in reader:
                    if part.name == "payload_json":
                        payload = json.loads(await part.text())
                    elif part.name == "file":
                        image = await part.read(decode=False)
                        img_name = part.filename or img_name
            else:
                payload = await request.json()
        except Exception as e:
            log.warning("Bad Dink request: %s", e)
            return web.Response(status=400, text="bad request")
        if not isinstance(payload, dict):
            return web.Response(status=400, text="no payload")
        if not self.allowed(payload, owner):
            return web.Response(status=204)
        task = asyncio.create_task(self.run(payload, image, img_name))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return web.Response(status=204)   # answer right away so Dink doesn't send it again

    # Function: allowed
    # Purpose: The purpose of this function is to check that a drop came through the right link. A personal link only
    #   works for that person's names. Once somebody uses theirs, the shared link stops working for their names.
    # Inputs: payload, owner (who the personal link belongs to, or None for the shared link)
    # Outputs: True or False
    def allowed(self, payload: dict, owner: int | None) -> bool:
        rsn = str(payload.get("playerName") or "")
        uid = db.discord_for(rsn)
        ok = uid == owner if owner else not (uid and db.uses_own_link(uid))
        if not ok:
            log.warning("Ignored a message from Dink for %s: wrong link", rsn)
        return ok

    # Function: run
    # Purpose: The purpose of this function is to skip anything Dink already sent, then process the rest.
    # Inputs: payload, image, img_name
    # Outputs: None
    async def run(self, payload: dict, image: bytes | None, img_name: str):
        try:
            key, seconds = self.fingerprint(payload)
            if not db.first_time(key, seconds):
                log.info("Skipped a repeat from Dink: %s", key)
                return
            await self.process(payload, image, img_name)
        except Exception:
            log.exception("Dink processing failed")

    # Function: fingerprint
    # Purpose: The purpose of this function is to describe a drop, kill or death so a repeat can be spotted. The kill
    #   count tells two of the same drop apart. Without one, the same thing within 60 seconds is a repeat.
    # Inputs: p
    # Outputs: The description, and how many seconds it stays a repeat
    def fingerprint(self, p: dict) -> tuple[str, int]:
        extra = p.get("extra") or {}
        kc = extra.get("count") if p.get("type") == "KILL_COUNT" else extra.get("killCount")
        items = sorted(f"{it.get('name')}x{it.get('quantity') or 1}" for it in extra.get("items") or [])
        parts = [p.get("type"), db.key(p.get("playerName") or ""), extra.get("source") or extra.get("boss")
                 or extra.get("petName") or extra.get("killerName"), kc, extra.get("valueLost"),
                 (extra.get("skills") or {}).get("totalExperience"), *items]
        return "|".join(str(x) for x in parts), 86400 if kc else 60

    # ------------------------------------------------------------------ logic
    # Function: hit_line
    # Purpose: The purpose of this function is to write out which tile a drop is for.
    # Inputs: ev, team, name, fits (the tiles it fits)
    # Outputs: One line of text
    def hit_line(self, ev, team, name: str, fits: list) -> str:
        left = db.open_tiles(ev["id"], team["id"], [t["id"] for t in fits])
        if not left:
            return f"{name}: nothing left to use it on"
        return f"{db.label(left[0])} {left[0]['name']}" if len(left) == 1 else f"{name}: fits {len(left)} tiles, pick one below"

    # Function: process
    # Purpose: The purpose of this function is to match a drop, pet or kill to bingo tiles, post it, and count
    #   it.
    # Inputs: p, image, img_name
    # Outputs: None
    async def process(self, p: dict, image: bytes | None, img_name: str):
        kind, rsn, extra = p.get("type"), (p.get("playerName") or "").strip(), p.get("extra") or {}
        if not rsn:
            return
        uid = db.discord_for(rsn)
        if kind == "LOGIN":   # the XP loop adds it to the tiles within a minute
            if uid:
                xp.save(rsn, xp.from_dink(extra))
            return
        if kind == "DEATH":
            ch = self.bot.get_channel(int(banter.get_setting("deaths_channel", "0")))
            if uid and ch:
                line = banter.death_line(uid, rsn, (extra.get("killerName") or "").strip())
                if line:
                    await self.bot.get_cog("Bingo")._post(ch, f"💀 {line}", allowed_mentions=discord.AllowedMentions.none())
            return
        bingo = self.bot.get_cog("Bingo")
        ev = db.current_event()
        live = ev and ev["status"] == "active"
        team = db.team_for(ev["id"], uid) if (live and uid) else None
        tiles = db.all_tiles(ev["id"]) if team else []

        # what this notification gives us: [(item_name, qty, value_each)]
        got: list[tuple[str, int, int]] = []
        source = extra.get("source") or ""
        if kind == "LOOT":
            got = [(it.get("name", "?"), int(it.get("quantity") or 1), int(it.get("priceEach") or 0))
                   for it in extra.get("items") or []]
        elif kind == "PET":
            got = [(extra.get("petName") or "Pet", 1, 0)]
            source = "Pet"
        elif kind == "KILL_COUNT":
            boss = extra.get("boss") or ""
            for t in tiles:
                if t["type"] == "kc" and db.matches(t, boss):
                    await bingo.record(ev, team["id"], t, uid, rsn, f"{boss} kill", 1, "dink")
            return
        else:
            return   # COLLECTION etc. ignored (the LOOT for the same item already counts)

        if not got:
            return
        total = sum(q * v for _, q, v in got)

        # Function: hit
        # Purpose: The purpose of this function is to check if an item counts for a tile. "any pet" counts every
        #   pet.
        # Inputs: t, name
        # Outputs: True or False
        def hit(t, name):   # "any pet" in a tile's match list counts every pet
            return t["type"] == "drop" and (db.matches(t, name) or (kind == "PET" and "any pet" in db.patterns(t)))
        hits = []   # [(item name, tiles it fits)], one for each item no matter how big the stack is
        for name, _, _ in got:
            fits = [t for t in tiles if hit(t, name)]
            right = [t for t in fits if kind == "PET" or db.from_source(t, source)]
            if fits and not right:   # shows up in the log in case a boss is spelled different on the tile
                log.info("%s got %s from %r, but the tile wants %s", rsn, name, source,
                         " or ".join(sorted({s for t in fits for s in db.sources(t)})))
            if right:
                hits.append((name, right))

        # Post the drop (with Dink's screenshot) if it's for bingo or worth enough
        proof_url = link = None
        # bingo drops → the team's drops channel (or the event's); other big drops → the clan-wide DROPS_CHANNEL_ID
        ch = bingo.drops_channel(ev, team) if hits else self.bot.get_channel(DROPS_CHANNEL_ID)
        if ch and (hits or (uid and total >= MIN_VALUE)):
            names = ", ".join(f"{n}" + (f" ×{q}" if q > 1 else "") for n, q, _ in got)
            e = discord.Embed(title=f"{'🎯' if hits else '💰'} {rsn}: {names}"[:256], color=0xF1C40F if hits else 0x3498DB,
                              description=(f"From **{source}**" if source else "") + (f" · {gp(total)} gp" if total else ""))
            if uid:
                e.add_field(name="Player", value=f"<@{uid}>")
            if team:
                e.add_field(name="Team", value=team["name"])
            if hits:
                e.add_field(name="Bingo", value="\n".join(self.hit_line(ev, team, n, ts) for n, ts in hits)[:1024], inline=False)
            msg = None
            for with_picture in ([True, False] if image else [False]):   # try again without it if Discord says no
                kwargs = {}
                if with_picture:
                    kwargs["file"] = discord.File(io.BytesIO(image), filename=img_name)
                    e.set_image(url=f"attachment://{kwargs['file'].filename}")
                else:
                    e.set_image(url=None)
                try:
                    msg = await ch.send(embed=e, allowed_mentions=discord.AllowedMentions.none(), **kwargs)
                    break
                except discord.HTTPException as err:   # the drop still counts below
                    log.warning("Couldn't post a drop from %s: %s", rsn, err)
            link = msg.jump_url if msg else None
            if hits:   # the website and the history need their own copy
                await asyncio.to_thread(shots.save, link, image)
            if msg and msg.embeds and msg.embeds[0].image:
                proof_url = msg.embeds[0].image.url
            line = banter.drop_line(uid, rsn, [n for n, _, _ in got], source, total, gp(total))
            if line:
                await bingo._post(ch, line, allowed_mentions=discord.AllowedMentions.none())

        for name, fits in hits:
            await bingo.use_drop(ev, team, uid, rsn, name, [t["id"] for t in fits], proof_url, link)

        if not uid:
            log.info("Dink drop from unlinked RSN %s (%s)", rsn, source)


# Function: setup
# Purpose: The purpose of this function is to add the Dink receiver to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    await bot.add_cog(Dink(bot))
