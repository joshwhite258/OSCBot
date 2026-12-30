# Website
# Josh White
# Last Edited: 12/30/2026
# Purpose: Runs the bingo website and gives it the live data.
# Notes: Turn it on by setting SITE_PORT in .env. It's on its own port, away from the one Dink sends drops to. Nobody can
#   change anything from it, it only shows what's in the bot.

import asyncio
import hashlib
import json
import logging
import os
import time

from aiohttp import web
from discord.ext import commands

from services import bingo_db as db
from services import shots, site_data

log = logging.getLogger("oscbot.site")
PORT = int(os.getenv("SITE_PORT", "0") or 0)
SHOW_SHOTS = os.getenv("SITE_SHOTS", "").strip().lower() in ("1", "on", "yes", "true")
FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "site")
KEEP = 10   # seconds to reuse the data, so a lot of visitors don't slow the bot down
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                               "font-src https://fonts.gstatic.com; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


# Function: safe_headers
# Purpose: The purpose of this function is to add the security headers to every page.
# Inputs: request, response
# Outputs: None
async def safe_headers(request: web.Request, response: web.StreamResponse):
    response.headers.update(HEADERS)
    response.headers.setdefault("Cache-Control", "public, max-age=86400" if request.path.startswith(("/assets/", "/shots/"))
                                else "no-cache")


class Site(commands.Cog):
    # Function: __init__
    # Purpose: The purpose of this function is to save the bot and a spot for the web server.
    # Inputs: bot
    # Outputs: None
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.runner: web.AppRunner | None = None
        self.lock = asyncio.Lock()
        self.saved, self.tag, self.at = b"", "", 0.0

    # Function: cog_load
    # Purpose: The purpose of this function is to start the website.
    # Inputs: None
    # Outputs: None
    async def cog_load(self):
        shots.init()
        if not PORT:
            return
        app = web.Application()
        app.on_response_prepare.append(safe_headers)
        app.router.add_get("/", self.home)
        app.router.add_get("/api/bingo", self.data)
        app.router.add_static("/assets/", os.path.join(FOLDER, "assets"))
        if SHOW_SHOTS:
            app.router.add_static("/shots/", shots.FOLDER)
        app.router.add_get("/{file:site\\.(?:css|js)}", self.page_file)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "0.0.0.0", PORT).start()
        log.info("Website is on port %s", PORT)

    # Function: cog_unload
    # Purpose: The purpose of this function is to shut the website down.
    # Inputs: None
    # Outputs: None
    async def cog_unload(self):
        if self.runner:
            await self.runner.cleanup()

    # Function: home
    # Purpose: The purpose of this function is to send the page.
    # Inputs: request
    # Outputs: The page
    async def home(self, request: web.Request) -> web.StreamResponse:
        return web.FileResponse(os.path.join(FOLDER, "index.html"))

    # Function: page_file
    # Purpose: The purpose of this function is to send the page's style and code.
    # Inputs: request
    # Outputs: The file
    async def page_file(self, request: web.Request) -> web.StreamResponse:
        return web.FileResponse(os.path.join(FOLDER, request.match_info["file"]))

    # Function: data
    # Purpose: The purpose of this function is to send the live data. If it's the same as what they have, it just says so.
    # Inputs: request
    # Outputs: The data as JSON
    async def data(self, request: web.Request) -> web.Response:
        async with self.lock:
            if time.monotonic() - self.at > KEEP:
                try:
                    out = await asyncio.to_thread(site_data.build, self.bot.get_cog("Bingo").team_rows, SHOW_SHOTS)
                    self.saved = json.dumps(out, separators=(",", ":")).encode()
                    self.tag = '"' + hashlib.sha256(self.saved).hexdigest()[:16] + '"'
                except Exception:   # keep showing the last good copy
                    log.exception("Couldn't update the website data")
                self.at = time.monotonic()
        if not self.saved:
            return web.json_response({}, status=503)
        if request.headers.get("If-None-Match") == self.tag:
            return web.Response(status=304, headers={"ETag": self.tag})
        r = web.Response(body=self.saved, content_type="application/json", headers={"ETag": self.tag})
        r.enable_compression()
        return r


# Function: setup
# Purpose: The purpose of this function is to add the website to the bot.
# Inputs: bot
# Outputs: None
async def setup(bot: commands.Bot):
    db.init()
    await bot.add_cog(Site(bot))
