OSCBOT
======

This is the Discord bot I made for my Old School RuneScape clan, OSC (Old School Cool).

The main thing it does is run our clan bingos. We used to have everybody post their
drops by hand and somebody had to keep the board updated, and it was a pain. Now the bot
does it. It uses the Dink plugin on RuneLite, so when you get a drop it sees it, posts the
screenshot as proof, and marks it on the board for your team. You just play the game.

It also handles rank-ups for the clan.

It's written in Python with discord.py, and I run it on my home server.


HOW TO USE IT IF YOU'RE PLAYING
-------------------------------

1. Do /rsn link and put in your in-game name. You only have to do this once.
2. Get the Dink plugin on RuneLite, then do /rsn setup. It gives you your own link. Paste
   it into Dynamic Config URL under Advanced in Dink's settings, and it fills in the rest.
   Don't share your link. It only works for your names.
3. Play. That's it.

/rsn link        Links your RuneScape name to your Discord so your drops count
/rsn setup       Gives you your own link that sets Dink up for you
/rsn unlink      Takes a name off
/rsn show        Shows what names are linked to you or somebody else
/bingo board     Shows your team's board (or another team's if you pick one)
/bingo standings Shows who's winning
/bingo tiles     Lists every tile and how it gets tracked
/bingo xp        Shows your team's XP tiles and who gained what
/bingo submit    For stuff Dink can't see, like a drop on mobile or going dry. Attach a
                 screenshot and an admin approves it or denies it


HOW TO RUN A BINGO (ADMINS)
---------------------------

The short version: create it, fill the teams, load the tiles, start it.

Setting it up:

/bingo create       Makes a new bingo. It makes its own channels, and it can make the
                    teams for you too. Turn on lockout if you want the first team to
                    finish a tile to be the only one that gets it
/bingo team         Makes a team, or replaces who's on it
/bingo addmember    Adds one person to a team. Works in the middle of a bingo too
/bingo removemember Takes somebody off their team
/bingo rename       Changes a team's name, color or emoji
/bingo removeteam   Deletes a team
/bingo template     Gives you a spreadsheet (CSV) to fill in with your tiles
/bingo loadtiles    Loads that spreadsheet onto the board
/bingo addtile      Adds one tile at a time if you don't want to use the spreadsheet
/bingo removetile   Takes a tile off
/bingo linebonus    Sets the extra points for finishing a full row or column. 0 is off
/bingo channels     Changes where the board and the drops get posted

Running it:

/bingo check        Tells you what's wrong before you start, like people with no name linked
/bingo start        Starts it. Drops count from here on. You can give it a password for
                    everybody to put in the Clan Events plugin, and admins see it when they
                    review a screenshot
/bingo adjust       Adds progress to a team by hand
/bingo log          Shows the last 20 things that counted, with an ID for each one
/bingo undo         Takes one of those back, using the ID from the log
/bingo end          Ends it and posts the final board. Any screenshots nobody reviewed get
                    thrown out, so nothing carries over to the next one

After it's over:

/bingo archive      Keeps the channels but makes them read-only
/bingo teardown     Deletes the channels and roles for good. You have to type DELETE so
                    nobody does it by accident

There are 5 kinds of tiles:

drop     An item or a pet. Dink picks it up by itself. You can use * for a wildcard, so
         "ahrim's *" counts any Ahrim's piece, and "any pet" counts any pet
kc       Boss kills. Dink picks these up too
xp       XP the whole team gains together, like 5m Fishing. Put the skill name for what it
         matches, or "overall" for every skill. It counts XP from mobile too
set      One of each item, like all 5 Pyromancer pieces. People send each one in with /bingo submit,
         pick which item it is, and an admin approves it. The tile is done when they have them all
manual   Anything else. People use /bingo submit and an admin approves it

In the spreadsheet, put a | between items if more than one thing counts for a tile. If a drop has
to come from a certain boss, put the boss under source. Leave it blank if it can be from anywhere.

A drop only counts for one tile, and a stack counts as one drop. If it fits more than one tile your
team still needs, the bot asks you which one you want. If there's only one left, it goes there by
itself. Anything nobody picked goes on the tile worth the most when the bingo ends.

For XP tiles, have everybody log out and back in right before you start, and log out before
you end it. The hiscores only change when you log out, and that's where the bot gets the XP.


RANKS
-----

The bot looks at everybody's Discord roles and remembers their ranks. It finds the roles by
name, so there's nothing to change if you move it to a new server. It never takes a rank
away by itself.

/applyrank    Ask for a rank. It goes to the admins and they approve it or deny it
/pvmrankup    Shows your PVM rank and what you need for the next one
/rankup       (Admin) Gives somebody a rank
/listroles    (Admin) Shows which role goes with each rank, and any that are missing

/ranks pull      (Admin) Saves the ranks everybody has right now. Changes nothing on Discord
/ranks restore   (Admin) Gives people back ranks they're missing. Shows you the list first
/ranks remove    (Admin) Takes a rank away

A new PVM rank replaces your old one. Stuff like OG, Maximus or Ironman stays.

The PVM ranks go Senator, Monarch, TzTok, Infantry, Myth, Armadylean, Goblin, TzKal,
Skulled, Beast. What you need for each one is in ranks_config.py.


OTHER COMMANDS
--------------

/ping             Checks if the bot is alive
/setname          Changes your nickname in the server
/debug_setup      (Admin) Checks that the channels, roles and permissions are set up right
/oscbot update    (Admin) Pulls the newest code from GitHub and restarts the bot
/oscbot cleanup   (Admin) Deletes the bot's old messages in a channel. Keeps bingo results


MAKING THE BOT TALK
-------------------

The bot has a mouth on it. It comments on expensive drops, makes fun of people when they
die, and during a bingo it acts like an announcer. It calls out when a team takes the lead,
goes on a streak, catches up, or has one guy carrying everybody.

/oscbot alert      (Admin) Posts and pins a message everybody should see
/oscbot alertclear (Admin) Takes that alert off the website
/oscbot say        (Owner) Talk through the bot. Mostly for messing with my friends
/banter add        (Owner) Adds a line, for everybody or just one person. You can also make
                   it only go off for a certain boss or item
/banter list       (Owner) Shows the lines you added
/banter remove     (Owner) Deletes one
/banter settings   (Owner) Turns stuff on and off, sets the deaths channel, how expensive a
                   drop has to be, and what time the good morning message goes out
/banter optout     Anybody can use this if they don't want to be made fun of

For deaths to show up, people need Dink set up with their link from /rsn setup.


CHANGING HOW THE BOARD LOOKS
----------------------------

Put these in a folder called assets and the bot uses them on every board:

assets/board_bg.png   The background. It stretches to fit whatever size the board is
assets/logo.png       Your clan logo. It goes in the top right corner

.jpg works too. If they're not there you just get a plain dark board.


RUNNING IT YOURSELF
-------------------

  python -m venv .venv
  .venv/bin/pip install -r requirements.txt
  cp .env.example .env
  .venv/bin/python Botty.py

Fill in the .env before that last step. You only need TOKEN, GUILD_ID and ADMINS_ROLE_ID
to get it going. Set DINK_SECRET and DINK_PUBLIC_URL too if you want the drop tracking.

Turn on Server Members and Message Content for the bot in the Discord Developer Portal.
It also needs Manage Channels and Manage Roles in your server, and its role has to be above
the team roles and rank roles or it can't hand them out.
