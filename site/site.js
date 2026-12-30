// OSC Bingo Site (code)
// Josh White
// Last Edited: 12/30/2026
// Purpose: Gets the live data from the bot and draws the board, team pages, leaderboard, XP and past bingos.
// Notes: It only reads. Checks for new data every 30 seconds, and any tile a team just took gets played on the board.

const $ = id => document.getElementById(id);
const HOUR = 3600e3, CHECK = 30e3, DENSE = 8;   // boards wider than 8 get the small tiles
const CALM = matchMedia('(prefers-reduced-motion:reduce)').matches;
const CAPTAINS = ['knight', 'archer', 'goblin'], PLACES = ['1st', '2nd', '3rd'];
let D = null, B = null, tag = '', run = 0, playing = false, who = -1, by = 'pts', skill = '', find = '', zoom = false;

// Function: esc
// Purpose: The purpose of this function is to make text safe to put on the page.
// Inputs: s
// Outputs: The safe text
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);

// Function: cap
// Purpose: The purpose of this function is to capitalize the first letter of every word.
// Inputs: s
// Outputs: The text
const cap = s => String(s).replace(/(^|[\s(])([a-z])/g, (m, a, b) => a + b.toUpperCase()).replace(/ Of /g, ' of ').replace(/ The /g, ' the ');

// Function: icon
// Purpose: The purpose of this function is to show the picture for a kind of tile.
// Inputs: k
// Outputs: The picture as HTML
const icon = k => `<img class="px" src="assets/icons/${{set: 'manual', drop: 'drop', kc: 'kc', xp: 'xp', manual: 'manual', pet: 'pet', cup: 'cup'}[k] || 'drop'}.webp" alt="">`;

// Function: place
// Purpose: The purpose of this function is to write what place somebody is in.
// Inputs: i (0 for first)
// Outputs: Text like "1st"
const place = i => PLACES[i] || `${i + 1}th`;

// Function: ago
// Purpose: The purpose of this function is to write how long ago something happened.
// Inputs: ms
// Outputs: Text like "2 hr ago"
const ago = ms => {
  const m = Math.max(1, Math.round((Date.now() - ms) / 6e4));
  return m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} hr ago` : m < 2160 ? '1 day ago' : `${Math.round(m / 1440)} days ago`;
};

// Function: short
// Purpose: The purpose of this function is to shorten a big number, like 1250000 to 1.25M.
// Inputs: n
// Outputs: The number as text
const short = n => n >= 1e6 ? `${Math.floor(n / 1e4) / 100}M` : n >= 1e4 ? `${Math.floor(n / 1e3)}K` : String(n);

// Function: pct
// Purpose: The purpose of this function is to turn progress into a bar width.
// Inputs: a, b
// Outputs: A percent, 100% at most
const pct = (a, b) => `${Math.min(100, a / (b || 1) * 100).toFixed(1)}%`;

// Function: status
// Purpose: The purpose of this function is to write how a team is doing on a tile.
// Inputs: t, k (which team)
// Outputs: Text like "Done" or "2 / 5"
const status = (t, k) => t.state[k] == 2 ? 'Done' : t.state[k] == 1 ? 'Waiting on admins' : `${short(t.got[k])} / ${short(t.need)}`;

// Function: ranked
// Purpose: The purpose of this function is to put the teams in order, best first.
// Inputs: None
// Outputs: List of teams with which one they are (k)
const ranked = () => B.teams.map((t, k) => ({...t, k})).sort((a, b) => b.pts - a.pts || b.done - a.done || a.k - b.k);

// Function: lines
// Purpose: The purpose of this function is to find the full rows and columns a team has.
// Inputs: k (which team)
// Outputs: List of lines with the name and where it goes on the board
function lines(k) {
  const n = B.cols, rows = Math.ceil(B.tiles.length / n), out = [], done = i => B.tiles[i]?.state[k] == 2;
  for (let r = 0; r < rows; r++) if ([...Array(n)].every((_, c) => done(r * n + c))) out.push({name: `row ${r + 1}`, area: `${r + 1}/1/${r + 2}/${n + 1}`});
  for (let c = 0; c < n; c++) if ([...Array(rows)].every((_, r) => done(r * n + c))) out.push({name: `column ${String.fromCharCode(65 + c)}`, area: `1/${c + 1}/${rows + 1}/${c + 2}`});
  return out;
}

// Function: fill
// Purpose: The purpose of this function is to color a finished tile. If more than one team has it, it's split between them.
// Inputs: ks (which teams have it)
// Outputs: The style as text
function fill(ks) {
  if (!ks.length) return '';
  const part = 100 / ks.length, colors = ks.map(k => `color-mix(in srgb,${B.teams[k].color} 58%,#0000)`);
  return `--c:${B.teams[ks[0]].color};--fill:linear-gradient(135deg,${colors.map((c, i) => `${c} ${i * part}% ${(i + 1) * part}%`).join(',')})`;
}

// Function: board
// Purpose: The purpose of this function is to draw the bingo board, for everybody or for one team.
// Inputs: only (which team, or nothing for the shared board)
// Outputs: The board as HTML
function board(only) {
  const teams = only == null ? B.teams.map((_, k) => k) : [only], dense = B.cols > DENSE;
  const tiles = B.tiles.map((t, i) => {
    const has = teams.filter(k => t.state[k] == 2);
    const bars = teams.map(k => `<i class="${t.state[k] == 1 ? 'wait' : ''}" style="--c:${B.teams[k].color};--p:${pct(t.got[k], t.need)}"></i>`).join('');
    const say = `${t.id} ${t.name}, ${t.pts} points. ${teams.map(k => `${B.teams[k].name}: ${status(t, k)}`).join('. ')}`;
    return `<button class="t ${has.length ? 'done' : ''}" data-t="${i}" aria-label="${esc(say)}" title="${esc(t.name)}" style="grid-area:${(i / B.cols | 0) + 1}/${i % B.cols + 1};${fill(has)}"><span class="id">${t.id}</span><span class="pt">${t.pts}</span>${icon(t.type)}<b>${esc(t.name)}</b><span class="ch">${bars}</span></button>`;
  }).join('');
  const full = only == null ? '' : lines(only).map(l => `<span class="line" style="grid-area:${l.area};--c:${B.teams[only].color}"></span>`).join('');
  return `<div class="tools"><input id="find" type="search" placeholder="Find an item or a boss" aria-label="Find an item or a boss" value="${esc(find)}">
    ${dense ? `<button class="btn" id="zoom" aria-pressed="${zoom}">Zoom in</button>` : ''}${only == null ? '<button class="btn" id="again">Replay today</button>' : ''}</div>
    <div class="fxw ${dense ? 'dense' : 'big-tiles'} ${zoom ? 'zoom' : ''}"><div class="scroll"><div class="board" style="--n:${B.cols}">${tiles}${full}</div></div><div class="fx" id="fx"></div></div>`;
}

// Function: filter
// Purpose: The purpose of this function is to fade the tiles that don't match what's typed in the search box.
// Inputs: None
// Outputs: None
function filter() {
  const f = find.trim().toLowerCase();
  document.querySelectorAll('.board .t').forEach(el => {
    const t = B.tiles[el.dataset.t];
    el.classList.toggle('off', !!f && ![t.id, t.name, ...t.from, ...t.items].some(x => x.toLowerCase().includes(f)));
  });
}

// Function: feed
// Purpose: The purpose of this function is to list drops, newest first.
// Inputs: rows
// Outputs: The list as HTML
function feed(rows) {
  if (!rows.length) return '<p>Nothing yet.</p>';
  return `<ul class="feed">${rows.map(d => {
    const t = (d.bonus ? B.extras : B.tiles).find(x => x.id == d.tile), pic = d.shot ? `<a href="shots/${d.shot}" target="_blank"><img class="pic" src="shots/${d.shot}" alt="Screenshot of the drop" loading="lazy"></a>` : icon(d.bonus ? 'pet' : t.type);
    return `<li><span class="shot">${pic}</span><span><b>${esc(cap(d.item || t.name))}</b><br><small><span class="dot" style="--c:${B.teams[d.team].color}"></span>${esc(d.who)}, ${d.bonus ? 'bonus' : d.tile}, ${ago(d.at)}${d.ok ? '' : ', waiting on admins'}</small></span></li>`;
  }).join('')}</ul>`;
}

// Function: bonuses
// Purpose: The purpose of this function is to list the pets and jars, with the ones that are already taken marked.
// Inputs: only (which team, or nothing for everybody)
// Outputs: The section as HTML
function bonuses(only) {
  if (!B.extras.length) return '';
  const teams = only == null ? B.teams.map((_, k) => k) : [only];
  return `<section class="parch" style="margin-top:16px"><h2>Pets and jars</h2><p>Each one is worth a point the first time your team gets it.</p><div class="chips">${B.extras.map((t, i) => {
    const has = teams.filter(k => t.state[k] == 2);
    return `<button data-x="${i}" class="${has.length ? 'got' : ''}">${has.map(k => `<span class="dot" style="--c:${B.teams[k].color}"></span>`).join('')}${esc(t.name)}</button>`;
  }).join('')}</div></section>`;
}

// Function: open
// Purpose: The purpose of this function is to open the pop-up for a tile: what counts, where to get it and who has it.
// Inputs: t, bonus (True for a pet or jar)
// Outputs: None
function open(t, bonus) {
  const how = {drop: t.need > 1 ? `Your team needs ${t.need} drops. A stack counts as one.` : 'One drop finishes it.', set: 'Your team needs one of each. Send in each piece with /bingo submit.', kc: `${t.need} kills as a team.`, xp: `${short(t.need)} XP as a team.`, manual: 'Send in a screenshot with /bingo submit.'}[t.type];
  const items = t.type == 'drop' || t.type == 'set' ? t.items.filter(x => !/[*?]|^any /.test(x)).slice(0, 8) : [];
  const drops = B.drops.filter(d => d.tile == t.id && d.bonus == bonus);
  $('tile').className = 'parch';
  $('tile').innerHTML = `<div class="top">${icon(bonus ? 'pet' : t.type)}<div><h2 id="tile-name">${esc(t.name)}</h2><p>${bonus ? 'Bonus' : t.id}, ${t.pts} point${t.pts == 1 ? '' : 's'}</p></div><button class="x" id="shut" aria-label="Close">X</button></div>
    <div class="go">${t.from.length ? `<p><b>Get it from:</b> ${esc(t.from.map(cap).join(' or '))}</p>` : ''}<p>${how}</p>${items.length ? `<p><b>Wiki:</b> ${items.map(x => `<a href="https://oldschool.runescape.wiki/?search=${encodeURIComponent(x)}" target="_blank" rel="noopener">${esc(cap(x))}</a>`).join(', ')}</p>` : ''}</div>
    ${B.teams.map((m, k) => `<div class="bar ${t.state[k] == 1 ? 'wait' : ''}" style="--c:${m.color};--p:${pct(t.got[k], t.need)}"><span>${esc(m.name)}</span><b>${status(t, k)}</b><u></u></div>`).join('')}
    ${drops.length ? `<h3 style="margin-top:18px">Who got it</h3>${feed(drops.slice(0, 12))}` : ''}`;
  $('tile').showModal();
}

const PAGE = {
  // Function: board (page)
  // Purpose: The purpose of this function is to build the home page. It shows the live board, or the last winner if no bingo is on.
  // Inputs: None
  // Outputs: The page as HTML
  board() {
    const alert = D.alert ? `<section class="note parch"><b>From the admins</b><p>${esc(D.alert)}</p></section>` : '';
    if (!B) {
      const h = D.history[0], w = h?.teams[0];
      return `<div class="head"><h1>${D.soon ? `${esc(D.soon)} is coming up` : 'No bingo right now'}</h1><p>The live board shows up here when it starts.</p></div>${alert}
        ${w ? `<section class="parch champ">${icon('cup')}<div><h2>${esc(w.name)} won the last one</h2><p>${esc(h.name)}, ${date(h.ended)}. They finished with ${w.pts} points${h.teams[1] ? `, ${w.pts - h.teams[1].pts} ahead of ${esc(h.teams[1].name)}` : ''}.</p><p>${esc(w.who.join(', '))}</p><p><a href="#history">See past bingos</a></p></div></section>` : ''}`;
    }
    const top = ranked(), over = B.status == 'checking';
    return `<div class="head"><h1>${esc(B.name)}</h1><p>${over ? 'It\'s over! The admins are doing the final checks.' : `Started ${ago(B.started)}.`}${B.drops[0] ? ` Last drop ${ago(B.drops[0].at)}.` : ''}</p></div>
      <div class="score">${top.map((r, i) => `<a href="#team-${r.k + 1}" style="--c:${r.color}"><span class="big">${r.pts}</span><b>${esc(r.name)}</b><small>${r.done} of ${B.tiles.length} tiles${r.lineBonus ? `, +${r.lineBonus} from lines` : ''}${r.extras ? `, +${r.extras} pets and jars` : ''}${r.waiting ? `<br>${r.waiting} waiting on admins` : ''}</small><em>${place(i)}</em></a>`).join('')}</div>
      ${alert}<section class="ann slab"><img src="assets/announcer.webp" alt=""><div><b>Announcer</b><p id="cap" aria-live="polite">${esc(talk())}</p></div></section>
      ${board()}<section class="slab" style="margin-top:16px"><h2>Latest drops</h2>${feed(B.drops.slice(0, 12))}</section>${bonuses()}`;
  },

  // Function: team
  // Purpose: The purpose of this function is to build one team's page.
  // Inputs: k (which team)
  // Outputs: The page as HTML
  team(k) {
    const m = B.teams[k], mine = B.players.filter(p => p.team == k).sort((a, b) => b.pts - a.pts || b.drops - a.drops);
    const near = B.tiles.filter(t => !t.state[k] && t.got[k] > 0).sort((a, b) => b.got[k] / b.need - a.got[k] / a.need).slice(0, 8);
    return `<section class="banner" style="--c:${m.color}"><h1>${esc(m.name)}</h1><div><span class="big">${m.pts}</span>points</div><div><span class="big">${m.done}/${B.tiles.length}</span>tiles</div><div><span class="big">${place(ranked().findIndex(r => r.k == k))}</span>place</div></section>
      ${near.length ? `<section class="parch gap"><h2>Already started</h2><div class="near">${near.map(t => `<div class="bar" style="--c:${m.color};--p:${pct(t.got[k], t.need)}"><span>${t.id} ${esc(t.name)}</span><b>${status(t, k)}</b><u></u></div>`).join('')}</div></section>` : ''}
      ${board(k)}<div class="two"><section class="slab"><h2>Team drops</h2>${feed(B.drops.filter(d => d.team == k).slice(0, 40))}</section>
      <section class="slab"><h2>Roster</h2>${mine.map(p => `<div class="bar"><b>${esc(p.name)}</b><span>${p.pts} pts, ${p.drops} drop${p.drops == 1 ? '' : 's'}</span></div>`).join('')}</section></div>${bonuses(k)}`;
  },

  // Function: leaders
  // Purpose: The purpose of this function is to build the leaderboard of who is contributing the most.
  // Inputs: None
  // Outputs: The page as HTML
  leaders() {
    const rows = B.players.filter(p => who < 0 || p.team == who).sort((a, b) => b[by] - a[by] || b.pts - a.pts || a.name.localeCompare(b.name)), max = rows[0]?.[by] || 1;
    const names = {pts: 'Points', drops: 'Drops'};
    return `<div class="head"><h1>Leaderboard</h1><p>Points for a tile are split by who did how much of it.</p></div>
      <div class="ctl" role="group" aria-label="Team">${[{name: 'Everybody'}, ...B.teams].map((t, i) => `<button class="btn" data-w="${i - 1}" aria-pressed="${i - 1 == who}">${i ? `<span class="dot" style="--c:${t.color}"></span> ` : ''}${esc(t.name)}</button>`).join('')}</div>
      <section class="parch lead"><div class="lh"><span></span><span>Player</span>${Object.keys(names).map(k => `<button data-b="${k}" aria-pressed="${k == by}">${names[k]}</button>`).join('')}</div>${rows.map((p, i) => `<div style="--c:${B.teams[p.team].color};--p:${pct(p[by], max)}"><span>${i + 1}</span><span class="nm"><b>${esc(p.name)}</b><u></u></span><span>${p.pts}</span><span>${p.drops}</span></div>`).join('')}</section>`;
  },

  // Function: xp
  // Purpose: The purpose of this function is to build the XP page. It's only there if the board has XP tiles.
  // Inputs: None
  // Outputs: The page as HTML
  xp() {
    if (!B.skills.includes(skill)) skill = B.skills[0];
    const rows = B.xp.map(p => [p, p.xp[skill] || 0]).sort((a, b) => b[1] - a[1]), max = rows[0]?.[1] || 1;
    return `<div class="head"><h1>XP</h1><p>Gained since the bingo started.</p></div>
      <div class="ctl" role="group" aria-label="Skill">${B.skills.map(s => `<button class="btn" data-s="${esc(s)}" aria-pressed="${s == skill}">${esc(cap(s))}</button>`).join('')}</div>
      <section class="parch xp">${rows.map(([p, v], i) => `<div style="--c:${B.teams[p.team].color};--p:${pct(v, max)}"><span>${i + 1}</span><span>${esc(p.name)}</span><u></u><b>${short(v)}</b></div>`).join('')}</section>`;
  },

  // Function: history
  // Purpose: The purpose of this function is to build the past bingos page.
  // Inputs: None
  // Outputs: The page as HTML
  history() {
    if (!D.history.length) return '<div class="head"><h1>Past bingos</h1></div><section class="parch"><p>None yet. They show up here after they end.</p></section>';
    return `<div class="head"><h1>Past bingos</h1><p>Tap one to see the teams and who was on them.</p></div><div class="hist">${D.history.map((h, i) => `<details class="parch" ${i ? '' : 'open'}><summary>${icon('cup')}<h3>${esc(h.teams[0]?.name || 'Nobody')}</h3><span>${esc(h.name)}, ${date(h.ended)}</span><em>Teams</em></summary><div class="teams">${h.teams.map(t => `<div><b><span class="dot" style="--c:${t.color}"></span>${esc(t.name)}</b><p>${t.pts} points, ${t.done} tiles</p><p>${esc(t.who.join(', '))}</p></div>`).join('')}</div></details>`).join('')}</div>`;
  }
};

// Function: date
// Purpose: The purpose of this function is to write a date.
// Inputs: ms
// Outputs: Text like "January 31, 2027"
const date = ms => new Date(ms).toLocaleDateString('en-US', {month: 'long', day: 'numeric', year: 'numeric'});

// Function: talk
// Purpose: The purpose of this function is to get the last thing the announcer said, or the score if he hasn't said anything.
// Inputs: None
// Outputs: The text
function talk() {
  if (B.say) return B.say;
  const [a, b] = ranked();
  return !a?.pts ? 'The board is wide open. Somebody go get something.' : !b ? `${a.name} have ${a.pts} points.` : a.pts == b.pts ? `${a.name} and ${b.name} are tied at ${a.pts}.` : `${a.name} are up by ${a.pts - b.pts}.`;
}

// Function: show
// Purpose: The purpose of this function is to draw the tabs and the page that's picked. Team tabs only show during a bingo.
// Inputs: None
// Outputs: None
function show() {
  const tabs = [['board', 'Board'], ...(B ? [...B.teams.map((t, k) => [`team-${k + 1}`, t.name, t.color]), ['leaders', 'Leaderboard']] : []), ...(B?.skills.length ? [['xp', 'XP']] : []), ['history', 'History']];
  let at = location.hash.slice(1);
  if (!tabs.some(t => t[0] == at)) at = 'board';
  run++;
  playing = false;
  $('nav').innerHTML = tabs.map(([k, n, c]) => `<a href="#${k}" ${k == at ? 'aria-current="page"' : ''}>${c ? `<span class="dot" style="--c:${c}"></span>` : ''}${esc(n)}</a>`).join('');
  $('main').innerHTML = at.startsWith('team-') ? PAGE.team(at.slice(5) - 1) : PAGE[at]();
  const cur = $('nav').querySelector('[aria-current]');
  $('nav').scrollLeft = cur.offsetLeft - $('nav').offsetLeft - 60;
  if (B) filter();
}

// Function: taken
// Purpose: The purpose of this function is to list the tiles teams finished after a certain time, oldest first.
// Inputs: since
// Outputs: List of tile number, team and time
const taken = since => B.tiles.flatMap((t, i) => t.at.map((at, k) => ({i, k, at}))).filter(x => x.at > since && B.tiles[x.i].state[x.k] == 2).sort((a, b) => a.at - b.at);

// Function: style
// Purpose: The purpose of this function is to pick how a drop attacks its tile, going by its name.
// Inputs: t
// Outputs: magic, range or melee
const style = t => /staff|wand|mystic|mage|magic|trident|tome|orb|scroll|ahrim|ancestral|kodai|shadow|robe|sceptre|occult|rune|seers|ward|eternal/i.test(t.name) ? 'magic' : /bow|arrow|knife|dart|karil|armadyl|masori|ballista|archer|spined|hide|quiver|pegasian|thrown|ranger|pipe/i.test(t.name) ? 'range' : 'melee';

const ARROW = '<svg viewBox="0 0 54 54"><path d="M2 25h38v4H2z" fill="#a87a43"/><path d="M36 17 54 27 36 37z" fill="#e4e0d8"/><path d="M0 18l12 7v4L0 36l4-9z" fill="#fff"/></svg>';

// Function: play
// Purpose: The purpose of this function is to show tiles getting taken one by one. The team's captain does the attack that
//   fits the drop.
// Inputs: list (from taken)
// Outputs: None
async function play(list) {
  const fx = $('fx'), cap = $('cap'), wrap = document.querySelector('.fxw'), me = ++run;
  if (!fx || !cap || !list.length || CALM) return;
  const el = x => wrap.querySelector(`[data-t="${x.i}"]`), wait = ms => new Promise(r => setTimeout(r, ms)), off = () => me != run || !fx.isConnected;
  playing = true;
  fx.innerHTML = '';
  list.forEach(x => el(x).classList.add('pre'));
  await wait(300);
  for (const x of list) {
    if (off()) return;
    const t = B.tiles[x.i], m = B.teams[x.k], st = style(t), big = t.pts >= 5, guy = CAPTAINS[x.k % 3];
    const b = fx.getBoundingClientRect(), e = el(x).getBoundingClientRect(), X = e.left - b.left + e.width / 2, Y = e.top - b.top + e.height / 2, right = X < b.width * .42;
    const drop = B.drops.find(d => d.tile == t.id && !d.bonus && d.team == x.k);
    cap.textContent = `${drop ? drop.who : m.name} got ${t.name} for ${m.name}. GZ!`;
    const mask = `url(assets/captains/${guy}-${st}-cloth.webp)`;
    fx.innerHTML = `<div class="cap2" style="${right ? 'right' : 'left'}:-4px"><div class="guy"><img src="assets/captains/${guy}-${st}.webp" alt=""><i style="background:${m.color};-webkit-mask-image:${mask};mask-image:${mask}"></i></div></div>`;
    const h = fx.firstElementChild, img = h.firstElementChild, flip = right ? 'scaleX(-1)' : '';
    await img.firstElementChild.decode().catch(() => {});
    if (off()) return;
    const W = h.offsetWidth, H = W * 576 / 440;
    const foot = Math.min(b.height, Math.max(H, Y + H * .55));   // stand next to the tile, not at the bottom of a tall board
    h.style.bottom = `${b.height - foot}px`;
    h.style.transform = flip || 'none';
    h.animate([{transform: `translateX(${right ? 120 : -120}%) ${flip}`}, {transform: flip || 'none'}], {duration: 300, easing: 'ease-out'});
    await wait(560);
    if (off()) return;
    img.animate(st == 'range' ? [{transform: 'none'}, {transform: 'translateX(-7%)'}, {transform: 'none'}] : [{transform: 'none'}, {transform: 'rotate(-9deg)'}, {transform: 'rotate(13deg)'}, {transform: 'none'}], {duration: 340});
    const [px, py] = {range: [.93, .42], magic: [.8, .3], melee: [.72, .2]}[st], sx = right ? b.width - W * px : W * px, sy = foot - H * (1 - py);
    fx.insertAdjacentHTML('beforeend', st == 'magic' ? '<div class="orb" style="left:0;top:0"></div>' : `<div class="shotp" style="left:0;top:0">${st == 'range' ? ARROW : '<img src="assets/effects/sword.webp" alt="" width="54">'}</div>`);
    const a = fx.lastElementChild, mx = (sx + X) / 2, my = Math.min(sy, Y) - H * .3, path = [];
    for (let i = 0; i <= 12; i++) {
      const u = i / 12, v = 1 - u, dx = 2 * v * (mx - sx) + 2 * u * (X - mx), dy = 2 * v * (my - sy) + 2 * u * (Y - my);
      path.push({transform: `translate(${v * v * sx + 2 * v * u * mx + u * u * X}px,${v * v * sy + 2 * v * u * my + u * u * Y}px) rotate(${st == 'melee' ? u * 900 * (right ? -1 : 1) : Math.atan2(dy, dx) * 57.3}deg)`});
    }
    await a.animate(path, {duration: 480, fill: 'forwards'}).finished;
    if (off()) return;
    a.remove();
    el(x).classList.remove('pre');
    el(x).classList.add('pop');
    fx.insertAdjacentHTML('beforeend', `<img class="hit" src="assets/effects/hit-${big ? 'big' : st}.webp" alt="" style="left:${X}px;top:${Y}px">`);
    fx.lastElementChild.animate([{transform: 'translate(-50%,-50%) scale(.3)', opacity: 1}, {transform: 'translate(-50%,-50%) scale(1)', opacity: 1, offset: .5}, {transform: 'translate(-50%,-50%) scale(1.2)', opacity: 0}], {duration: 650, fill: 'forwards'});
    await wait(620);
  }
  if (off()) return;
  fx.innerHTML = '';
  cap.textContent = talk();
  playing = false;
}

// Function: load
// Purpose: The purpose of this function is to get the newest data. If something changed it redraws the page, and plays any
//   tile that was just taken.
// Inputs: None
// Outputs: None
async function load() {
  try {
    const r = await fetch('api/bingo', {headers: tag ? {'If-None-Match': tag} : {}, cache: 'no-store'});
    if (r.status == 304 || !r.ok) return;
    const fresh = await r.json(), had = new Set(B ? taken(0).map(x => `${x.i}:${x.k}`) : []), first = !D, same = B?.name == fresh.bingo?.name;
    tag = r.headers.get('ETag') || '';
    D = fresh;
    B = fresh.bingo;
    if (first) return start();
    const typing = document.activeElement?.id == 'find', y = scrollY, box = document.querySelector('.scroll'), spot = box && [box.scrollLeft, box.scrollTop];
    show();
    if (typing) { $('find')?.focus({preventScroll: true}); $('find')?.setSelectionRange(find.length, find.length); }
    if (spot) document.querySelector('.scroll')?.scrollTo(...spot);
    scrollTo(0, y);
    if (B && same) play(taken(0).filter(x => !had.has(`${x.i}:${x.k}`)).slice(-6));
  } catch (e) {
    if (!D) $('main').innerHTML = '<section class="parch"><h2>The bot isn\'t answering</h2><p>It might be restarting. This page keeps trying by itself.</p></section>';
  }
}

// Function: start
// Purpose: The purpose of this function is to show the page the first time. The first visit each day gets the intro, then
//   the tiles that were taken today.
// Inputs: None
// Outputs: None
function start() {
  show();
  const day = new Date().toDateString(), today = () => B && play(taken(Date.now() - 24 * HOUR).slice(-6));
  let seen = null;
  try { seen = localStorage.getItem('osc-day'); localStorage.setItem('osc-day', day); } catch {}
  if (seen == day || CALM) return;
  const box = $('intro');
  let done = false;
  const end = () => { if (done) return; done = true; box.hidden = true; box.innerHTML = ''; today(); };
  box.innerHTML = `<video muted playsinline autoplay><source src="assets/intro-${innerWidth < innerHeight ? 'tall' : 'wide'}.mp4" type="video/mp4"></video>`;
  box.hidden = false;
  box.firstChild.onended = end;
  box.onclick = end;
  addEventListener('keydown', end, {once: true});
  setTimeout(end, 6000);
}

addEventListener('hashchange', () => { if (!D) return; show(); if (scrollY > 300) $('main').scrollIntoView(); });
$('main').addEventListener('click', e => {
  const hit = k => e.target.closest(`[data-${k}]`)?.dataset[k], again = k => { show(); $('main').querySelector(k)?.focus({preventScroll: true}); };
  if (e.target.id == 'again') return play(taken(Date.now() - 24 * HOUR).slice(-6));
  if (e.target.id == 'zoom') { zoom = !zoom; return again('#zoom'); }
  if (hit('t') != null) return open(B.tiles[hit('t')], false);
  if (hit('x') != null) return open(B.extras[hit('x')], true);
  if (hit('w') != null) { who = +hit('w'); return again(`[data-w="${who}"]`); }
  if (hit('b')) { by = hit('b'); return again(`[data-b="${by}"]`); }
  if (hit('s')) { skill = hit('s'); again(`[data-s="${skill}"]`); }
});
$('main').addEventListener('input', e => { if (e.target.id == 'find') { find = e.target.value; filter(); } });
$('tile').addEventListener('click', e => { if (e.target.id == 'shut' || e.target == $('tile')) $('tile').close(); });
if (!CALM) $('castle').play().catch(() => {});
setInterval(() => { if (!document.hidden && !playing && !$('tile').open) load(); }, CHECK);
load();
