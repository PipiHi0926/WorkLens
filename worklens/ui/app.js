'use strict';
const App = (() => {
const $ = s => document.querySelector(s);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const KIND = {core:'核心工作', support:'支援工作', waste:'非工作', none:'不計性質'};
const MATCH = {site:'網站', app:'應用程式', title:'視窗標題'};
const WEEK = ['一','二','三','四','五','六','日'];
const S = {page:'', preset:'today', bucket:'hours', tab:'all', q:'', ruleQ:'', rule:{match:'site', cat:''}, day:null};
const icons = {};
let st = null, seq = 0, onMenuClose = null;

// ---------- backend ----------
async function py(name, ...args) {
  let r;
  try { r = await window.pywebview.api[name](...args); }
  catch (e) { r = {ok:false, error:'程式沒有回應，請重新開啟 WorkLens'}; }
  if (r.ok) return r.data;
  if (r.locked && st && st.manager) { await refresh(); route(); }
  const err = new Error(r.error); err.shown = true; throw err;
}
let toastTimer;
function toast(text) {
  const t = $('#toast'); t.textContent = text; t.className = 'on';
  // A modal dialog sits in the top layer, so the toast has to move into it to be seen.
  ($('#dialog').open ? $('#dialog') : document.body).append(t);
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = '', 3600);
}
const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { if (!e.shown) console.error(e); toast(e.shown ? e.message : '畫面發生錯誤，請重新整理'); } };

// ---------- formatting ----------
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const addDays = (s, n) => { const d = new Date(s + 'T12:00'); d.setDate(d.getDate() + n); return iso(d); };
const today = () => iso(new Date());
function human(sec) {
  const m = Math.round(sec / 60);
  if (m < 1) return sec > 0 ? '不到 1 分' : '0 分';
  return m >= 60 ? `${Math.floor(m / 60)} 小時 ${m % 60} 分` : `${m} 分`;
}
const pct = x => x > 0 && x < .005 ? '<1%' : Math.round(x * 100) + '%';
const clock = ts => { const d = new Date(ts * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const hourSpan = h => `${pad(h)}:00–${pad(h + 1)}:00`;
function dayName(s) { const d = new Date(s + 'T12:00'); return `${d.getMonth() + 1}/${d.getDate()}（${WEEK[(d.getDay() + 6) % 7]}）`; }
const cat = id => st.categories.find(c => c.id === id) || {id:'other', name:'未分類', color:0, kind:'none'};
const color = id => `var(--c${cat(id).color})`;
const sw = c => `<i class="sw" style="background:var(--c${c})"></i>`;

// ---------- icons ----------
const P = {
  overview:'<path d="M3 15V9M9 15V3M15 15V7"/>', timeline:'<path d="M2 5h6M10 5h6M2 9h3M7 9h9M2 13h9M13 13h3"/>',
  items:'<rect x="2.5" y="2.5" width="5" height="5" rx="1"/><rect x="10.5" y="2.5" width="5" height="5" rx="1"/><rect x="2.5" y="10.5" width="5" height="5" rx="1"/><rect x="10.5" y="10.5" width="5" height="5" rx="1"/>',
  team:'<circle cx="6.5" cy="6" r="2.8"/><path d="M1.5 15c.4-3 2.400-4.500 5-4.500s4.600 1.500 5 4.500M12 3.500a2.700 2.700 0 0 1 0 5M13.500 10.800c1.700.6 2.700 2 3 4.200"/>',
  rules:'<path d="M9.500 2.500H15a.5.5 0 0 1 .5.5v5.500l-7 7-6-6z"/><circle cx="12.300" cy="5.700" r=".8"/>',
  reports:'<rect x="2" y="3.500" width="14" height="11" rx="1.500"/><path d="m2.500 5 6.500 5 6.500-5"/>',
  settings:'<path d="M2 5h8M14 5h2M2 13h2M8 13h8"/><circle cx="12" cy="5" r="2"/><circle cx="6" cy="13" r="2"/>',
  notice:'<circle cx="9" cy="9" r="6.800"/><path d="M9 8.200v4M9 5.700v.1"/>', lock:'<rect x="3.500" y="8" width="11" height="7.500" rx="1.500"/><path d="M6 8V5.500a3 3 0 0 1 6 0V8"/>',
  open:'<rect x="3.500" y="8" width="11" height="7.500" rx="1.500"/><path d="M6 8V5.500a3 3 0 0 1 5.800-1"/>',
  pause:'<path d="M6 4v10M12 4v10"/>', play:'<path d="M5.500 3.500v11l9-5.500z"/>', down:'<path d="m5 7 4 4 4-4"/>', left:'<path d="m11 4-5 5 5 5"/>', right:'<path d="m7 4 5 5-5 5"/>',
  check:'<path d="m3.500 9.500 3.500 3.500 7.500-8"/>', trash:'<path d="M3 5h12M7 5V3h4v2M4.500 5l.7 10h7.600l.7-10"/>', plus:'<path d="M9 3.500v11M3.500 9h11"/>'
};
const I = n => `<svg class="i" viewBox="0 0 18 18" aria-hidden="true">${P[n]}</svg>`;
async function loadIcons(apps) {
  const need = [...new Set(apps)].filter(a => a && !(a in icons));
  if (need.length) { need.forEach(a => icons[a] = ''); Object.assign(icons, await py('icons', need)); }
}
const mono = name => `<span class="mono" aria-hidden="true">${esc([...String(name)][0] || '?')}</span>`;
const appIcon = (app, name) => /^data:image\/png;base64,/.test(icons[app] || '') ? `<img class="ico" alt="" src="${esc(icons[app])}">` : mono(name);

// ---------- floating pieces ----------
function place(el, box) {
  el.hidden = false; el.style.left = el.style.top = '0';
  const r = el.getBoundingClientRect();
  el.style.left = Math.max(8, Math.min(box.left, innerWidth - r.width - 8)) + 'px';
  el.style.top = (box.bottom + 4 + r.height > innerHeight - 8 ? Math.max(8, box.top - r.height - 4) : box.bottom + 4) + 'px';
}
function closeMenu(refocus) {
  const m = $('#menu'); if (m.hidden) return;
  m.hidden = true; m.innerHTML = ''; const a = onMenuClose; onMenuClose = null;
  if (a) { a.setAttribute('aria-expanded', 'false'); if (refocus) a.focus(); }
}
function openPop(anchor, html) {
  closeMenu(); const m = $('#menu');
  (anchor.closest('dialog') || document.body).append(m);
  m.innerHTML = html; onMenuClose = anchor; anchor.setAttribute('aria-expanded', 'true');
  place(m, anchor.getBoundingClientRect()); return m;
}
function menu(anchor, items, current, pick) {
  if (onMenuClose === anchor) return closeMenu();
  const m = openPop(anchor, items.map((o, i) => `<button role="menuitemradio" aria-checked="${o.value === current}" data-i="${i}">${o.color != null ? sw(o.color) : ''}${esc(o.label)}<span class="tick">${o.value === current ? I('check') : ''}</span></button>`).join(''));
  m.querySelectorAll('button').forEach(b => b.onclick = guard(async e => { e.stopPropagation(); const v = items[b.dataset.i].value; closeMenu(true); await pick(v); }));
  (m.querySelector('[aria-checked=true]') || m.firstElementChild).focus();
}
const catItems = () => st.categories.map(c => ({value:c.id, label:c.name, color:c.color}));
const picker = (act, label, extra = '', col = null, cls = '') => `<button class="pick ${cls}" data-act="${act}" ${extra} aria-haspopup="menu" aria-expanded="false">${col != null ? sw(col) : ''}<span class="cut">${esc(label)}</span>${I('down')}</button>`;
function tip(e, html) { const t = $('#tip'); t.innerHTML = html; t.hidden = false; const r = t.getBoundingClientRect();
  t.style.left = Math.max(8, Math.min(e.x + 14, innerWidth - r.width - 8)) + 'px'; t.style.top = (e.y + r.height + 20 > innerHeight ? e.y - r.height - 10 : e.y + 16) + 'px'; }
function dialog(html, wide) { const d = $('#dialog'); closeMenu(); d.className = wide ? 'wide' : ''; d.innerHTML = html; d.oncancel = null; if (!d.open) d.showModal(); return d; }
const closeDialog = () => { closeMenu(); document.body.append($('#menu'), $('#toast')); $('#dialog').close(); $('#dialog').innerHTML = ''; };
function confirmBox(title, text, button, run) {
  const d = dialog(`<h2>${esc(title)}</h2><p>${esc(text)}</p><p class="err"></p><div class="actions"><button class="btn" data-no>取消</button><button class="btn danger" data-yes>${esc(button)}</button></div>`);
  d.querySelector('[data-no]').onclick = closeDialog;
  d.querySelector('[data-yes]').onclick = async () => { try { await run(); closeDialog(); } catch (e) { d.querySelector('.err').textContent = e.message; } };
}
function askPin(then) {
  const d = dialog(`<h2>主管解鎖</h2><form><p class="soft">輸入主管密碼。閒置 10 分鐘或關閉視窗後會自動鎖定。</p><div class="fields"><label>主管密碼<input type="password" autocomplete="off" required></label></div><p class="err" role="alert"></p><div class="actions"><button type="button" class="btn" data-no>取消</button><button class="btn main">解鎖</button></div></form>`);
  d.querySelector('input').focus(); d.querySelector('[data-no]').onclick = closeDialog;
  d.querySelector('form').onsubmit = async e => { e.preventDefault();
    try { await py('unlock', d.querySelector('input').value); closeDialog(); await refresh(); then ? await then() : route(); }
    catch (x) { d.querySelector('.err').textContent = x.message; d.querySelector('input').select(); } };
}

// ---------- shell ----------
const PAGES = {overview:'總覽', timeline:'時間軸', items:'應用程式與網站', team:'單位總覽', rules:'分類規則', reports:'報表寄送', settings:'設定', notice:'記錄說明'};
const canSee = p => p === 'notice' || st.manager || st.perms[p] === true;
async function refresh() {
  st = await py('state');
  document.documentElement.classList.toggle('dark', st.theme === 'dark' || st.theme === 'system' && st.dark);
  side();
}
function side() {
  const s = st.paused ? ['已暫停記錄', st.pause_until ? `${clock(st.pause_until)} 自動繼續` : '直到手動繼續'] :
    st.recording === 'idle' ? ['閒置中', '有操作時自動繼續'] : st.recording === 'off' ? ['非記錄時段', '目前不記錄'] : ['正在記錄', st.now];
  const focused = document.activeElement && $('#side').contains(document.activeElement) && document.activeElement.dataset;
  const keep = focused && [focused.act, focused.page];
  $('#side').innerHTML = `<nav aria-label="主選單">${Object.entries(PAGES).filter(([p]) => canSee(p)).map(([p, n]) =>
    `<button data-act="go" data-page="${p}" ${S.page === p ? 'aria-current="page"' : ''}>${I(p)}${n}</button>`).join('')}</nav>
    <div class="status"><div class="live"><i class="dot ${st.paused || st.recording !== 'active' ? 'off' : ''}"></i><div class="cut"><b>${s[0]}</b><span class="soft">${esc(s[1])}</span></div></div>
    ${st.paused ? `<button class="btn" data-act="resume">${I('play')}繼續記錄</button>` : canSee('pause') ? `<button class="btn" data-act="pause" aria-haspopup="menu">${I('pause')}暫停</button>` : ''}
    ${st.has_pin ? `<button class="btn" data-act="lock">${st.manager ? I('open') + '結束主管模式' : I('lock') + '主管解鎖'}</button>` : ''}</div>`;
  if (keep && keep[0]) { const b = [...$('#side').querySelectorAll('[data-act]')].find(b => b.dataset.act === keep[0] && b.dataset.page === keep[1]); if (b) b.focus(); }
}
function route(p = S.page) {
  if (!canSee(p) || !PAGES[p]) p = Object.keys(PAGES).find(canSee);
  const changed = p !== S.page; S.page = p; side();
  return render(changed);
}
const render = guard(async changed => {
  const my = ++seq, html = await views[S.page]();
  if (my !== seq) return;           // a newer page was asked for meanwhile
  const top = changed ? 0 : $('#main').scrollTop, a = document.activeElement;
  const id = a && $('#main').contains(a) ? a.id : '', at = id && a.selectionStart;
  $('#main').innerHTML = html; $('#main').scrollTop = top; $('#tip').hidden = true;
  if (id && $('#' + id)) { $('#' + id).focus(); if (at != null) $('#' + id).setSelectionRange?.(at, at); }
  draw();
});

// ---------- date range ----------
function range() {
  const t = today();
  return {today:[t, t], yesterday:[addDays(t, -1), addDays(t, -1)], week:[addDays(t, -6), t], month:[addDays(t, -29), t]}[S.preset] || [S.first, S.last];
}
function rangeBar() {
  const [a, b] = range(), label = S.preset === 'custom' ? (a === b ? dayName(a) : `${dayName(a)} – ${dayName(b)}`) : '自訂';
  return `<div class="seg" role="group" aria-label="日期範圍">${[['today','今天'],['yesterday','昨天'],['week','近 7 天'],['month','近 30 天']].map(([k, n]) => `<button data-act="preset" data-k="${k}" aria-pressed="${S.preset === k}">${n}</button>`).join('')}<button data-act="custom" aria-pressed="${S.preset === 'custom'}" aria-haspopup="dialog">${label}</button></div>
  <span><button class="ghost" data-act="step" data-n="-1" aria-label="前一段期間">${I('left')}</button><button class="ghost" data-act="step" data-n="1" aria-label="後一段期間" ${b >= today() ? 'disabled style="opacity:.35"' : ''}>${I('right')}</button></span>`;
}
const head = (title, extra = '') => `<header><h1>${title}</h1>${extra}</header>`;
const nothing = (text = '這段期間沒有使用紀錄') => `<div class="empty"><b>${text}</b><span>可以改選其他日期。開始使用電腦後，紀錄會在幾秒內出現。</span></div>`;

// ---------- charts ----------
let chart = null;
function split(cats, total, thin) {
  return `<div class="split ${thin ? 'thin' : ''}" role="img" aria-label="${esc(cats.map(c => `${c.name} ${pct(c.sec / total)}`).join('、'))}">${cats.map(c => { const p = c.sec / total;
    return `<span style="flex:${c.sec} 0 0;background:var(--c${c.color});${c.color === 4 ? 'color:var(--on4)' : ''}" data-tip="${esc(JSON.stringify([c.name, human(c.sec) + '，' + pct(p)]))}">${!thin && p > .07 ? pct(p) : ''}</span>`; }).join('')}</div>`;
}
function draw() {
  const box = $('#chart'); if (!box || !chart) return;
  const {rows, hourly} = chart, W = box.clientWidth, H = 210, L = 52, B = 26, T = 8, ph = H - B - T;
  const sum = r => Object.values(r.cats).reduce((a, b) => a + b, 0), top = Math.max(...rows.map(sum), 60);
  const step = [300, 600, 900, 1800, 3600, 7200, 10800, 14400, 21600, 36000, 72000].find(s => top / s <= 4.02) || Math.ceil(top / 4 / 36000) * 36000, max = Math.ceil(top / step - .02) * step;
  const bw = (W - L) / rows.length, w = Math.min(24, Math.max(3, bw * .62)), y = v => T + ph - v / max * ph;
  const every = Math.ceil(rows.length / Math.max(1, Math.floor((W - L) / 52)));
  let out = '';
  for (let v = 0; v <= max; v += step) out += `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="var(--${v ? 'line' : 'axis'})"/><text x="${L - 10}" y="${y(v) + 4}" text-anchor="end">${max <= 3600 ? v / 60 + ' 分' : +(v / 3600).toFixed(1) + ' 時'}</text>`;
  rows.forEach((r, i) => {
    const x = L + bw * i + (bw - w) / 2, parts = st.categories.filter(c => r.cats[c.id] > 0); let at = 0, marks = '';
    parts.forEach((c, j) => { const last = j === parts.length - 1, y0 = y(at); at += r.cats[c.id]; const y1 = y(at) + (last ? 0 : 2), h = y0 - y1; if (h <= 0) return;
      const q = last ? Math.min(4, h, w / 2) : 0;
      marks += `<path fill="var(--c${c.color})" d="M${x} ${y0}V${y1 + q}Q${x} ${y1} ${x + q} ${y1}H${x + w - q}Q${x + w} ${y1} ${x + w} ${y1 + q}V${y0}Z"/>`; });
    const name = hourly ? hourSpan(r.key) : dayName(r.key), label = hourly ? pad(r.key) : r.key.slice(5).replace('-', '/');
    out += `<g ${at ? `tabindex="0" role="img" aria-label="${esc(name + ' ' + human(at))}"` : ''} data-col="${i}"><rect class="hit" x="${L + bw * i}" y="${T}" width="${bw}" height="${ph}"/>${marks}</g>`;
    if (i % every === 0) out += `<text x="${x + w / 2}" y="${H - 6}" text-anchor="middle">${label}</text>`;
  });
  box.innerHTML = `<svg class="chart" height="${H}" viewBox="0 0 ${W} ${H}">${out}</svg>`;
}
function colTip(i) {
  const r = chart.rows[i], list = st.categories.filter(c => r.cats[c.id] > 0), total = list.reduce((a, c) => a + r.cats[c.id], 0);
  return total ? `<b>${chart.hourly ? hourSpan(r.key) : dayName(r.key)}　${human(total)}</b>${list.sort((a, b) => r.cats[b.id] - r.cats[a.id]).map(c => `<div>${sw(c.color)}<span>${esc(c.name)}</span><span class="num">${human(r.cats[c.id])}</span></div>`).join('')}` : '';
}
function bars(list, kind) {
  if (!list.length) return `<p class="soft" style="padding:12px 0">${kind === 'site' ? '沒有網站紀錄' : '沒有應用程式紀錄'}</p>`;
  const top = list[0].sec;
  return `<div class="bars">${list.slice(0, 8).map(i => `<div class="row">${kind === 'app' ? appIcon(i.key, i.name) : mono(i.name)}<span class="cut" title="${esc(i.name)}">${esc(i.name)}</span><span class="num soft">${human(i.sec)}</span><span class="num r">${pct(i.share)}</span><div class="track"><i style="width:${i.sec / top * 100}%;background:${i.mixed ? 'var(--axis)' : color(i.cat)}" data-tip="${esc(JSON.stringify([i.name, i.mixed ? '內容屬於多個類別' : cat(i.cat).name]))}"></i></div></div>`).join('')}</div>`;
}
function ribbonSpan(days) {
  const all = days.flatMap(d => d.blocks).filter(b => b.tag !== 'idle');
  if (!all.length) return [0, 24];
  const a = Math.floor(Math.min(...all.map(b => b.s)) / 3600), b = Math.min(24, Math.ceil(Math.max(...all.map(b => b.e)) / 3600));
  return b - a < 4 ? [Math.max(0, Math.min(a, 20)), Math.max(0, Math.min(a, 20)) + 4] : [a, b];
}
const secClock = s => `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s % 3600 / 60))}`;
function ribbon(blocks, [a, b]) {
  const from = a * 3600, len = (b - a) * 3600;
  return `<div class="ribbon">${blocks.filter(k => k.e > from && k.s < from + len).map(k => { const s = Math.max(k.s, from), e = Math.min(k.e, from + len), off = k.tag === 'idle' || k.tag === 'paused';
    return `<i class="${off ? k.tag : ''}" style="left:${(s - from) / len * 100}%;width:${(e - s) / len * 100}%;${off ? '' : `background:${color(k.tag)}`}" data-tip="${esc(JSON.stringify([`${secClock(k.s)}–${secClock(k.e)}　${off ? (k.tag === 'idle' ? '閒置' : '暫停記錄') : cat(k.tag).name}`, k.top.join('、') || human(k.e - k.s)]))}"></i>`; }).join('')}</div>`;
}
function ticks([a, b]) { const n = b - a, s = n > 12 ? 3 : n > 6 ? 2 : 1; let o = '';
  for (let h = a; h <= b; h += s) o += `<span style="left:${(h - a) / n * 100}%;${h === a ? 'transform:none' : h === b ? 'transform:translateX(-100%)' : ''}">${pad(h)}:00</span>`; return `<div class="ticks">${o}</div>`; }

// ---------- pages ----------
const views = {
  async overview() {
    const [a, b] = range(), d = await py('overview', a, b), single = a === b;
    if (!d.active) { chart = null; return `<div class="wrap">${head('總覽', rangeBar())}<section class="panel">${nothing()}</section></div>`; }
    await loadIcons(d.apps.slice(0, 8).map(x => x.key));
    const m = Math.round(d.active / 60), list = d.cats.map(c => ({...cat(c.id), sec:c.sec}));
    const hourly = single || S.bucket === 'hours'; chart = {hourly, rows:hourly ? d.hours : d.days};
    if (hourly) { const used = d.hours.filter(h => Object.keys(h.cats).length).map(h => h.key); chart.rows = d.hours.slice(Math.max(0, Math.min(used[0], 8)), Math.max(18, used.at(-1) + 1)); }
    return `<div class="wrap">${head('總覽', rangeBar())}
    <section class="panel"><div class="hero"><div><div class="big">${m >= 60 ? `${Math.floor(m / 60)}<small>小時</small>` : ''}${m % 60}<small>分</small></div>
      <p class="soft">實際使用電腦，另有閒置 ${human(d.idle)}${d.paused ? `、暫停記錄 ${human(d.paused)}` : ''}</p></div>
      <dl class="facts"><div><dt>核心工作</dt><dd>${pct(d.core / d.active)}</dd></div>
      <div><dt>使用最多的時段</dt><dd>${hourSpan(d.peak.hour)}　${esc(cat(d.peak.cat).name)}</dd></div>
      <div><dt>最長連續專注</dt><dd>${d.focus >= 60 ? human(d.focus) : '尚無'}</dd></div>
      <div><dt>非工作最多的時段</dt><dd>${d.waste_peak ? `${hourSpan(d.waste_peak.hour)}　${human(d.waste_peak.sec)}` : '沒有紀錄'}</dd></div></dl></div>
      ${split(list, d.active)}
      <div class="legend">${[...list].sort((x, y) => y.sec - x.sec).map(c => `<div>${sw(c.color)}<span class="cut">${esc(c.name)}</span><span class="num soft">${human(c.sec)}</span><span class="num r">${pct(c.sec / d.active)}</span></div>`).join('')}</div></section>
    <section class="panel"><div class="head"><h2>${hourly ? '每小時' : '每日'}使用時間</h2>${single ? '' : `<div class="seg" role="group" aria-label="圖表單位"><button data-act="bucket" data-k="hours" aria-pressed="${hourly}">依時段</button><button data-act="bucket" data-k="days" aria-pressed="${!hourly}">依日期</button></div>`}</div><div id="chart" style="min-height:210px"></div></section>
    <div class="two"><section class="panel"><h2>應用程式</h2>${bars(d.apps, 'app')}</section><section class="panel"><h2>網站</h2>${bars(d.sites, 'site')}</section></div></div>`;
  },
  async timeline() {
    const [a, b] = range(), days = await py('timeline', a, b), span = ribbonSpan(days), used = days.filter(d => d.blocks.some(x => x.tag !== 'idle'));
    if (!used.length) return `<div class="wrap">${head('時間軸', rangeBar())}<section class="panel">${nothing()}</section></div>`;
    if (!used.some(d => d.day === S.day)) S.day = used[0].day;
    const log = await py('activity', S.day); await loadIcons(log.map(x => x.app));
    const seen = new Set(days.flatMap(d => d.blocks.map(x => x.tag)));
    return `<div class="wrap">${head('時間軸', rangeBar())}
    <section class="panel"><div class="days">${days.map(d => `<button class="day" data-act="day" data-k="${d.day}" aria-pressed="${d.day === S.day}">${dayName(d.day)}</button>${ribbon(d.blocks, span)}<span class="num r soft">${human(d.blocks.filter(x => x.tag !== 'idle' && x.tag !== 'paused').reduce((n, x) => n + x.e - x.s, 0))}</span>`).join('')}<span></span>${ticks(span)}<span></span></div>
      <div class="key" style="margin-top:12px">${st.categories.filter(c => seen.has(c.id)).map(c => `<span>${sw(c.color)}${esc(c.name)}</span>`).join('')}${seen.has('idle') ? '<span><i class="sw" style="background:var(--idle)"></i>閒置</span>' : ''}</div></section>
    <section class="panel"><h2>${dayName(S.day)}的活動</h2><table class="fixed"><colgroup><col style="width:124px"><col><col style="width:150px"><col style="width:110px"></colgroup><thead><tr><th>時間</th><th>使用內容</th><th>類別</th><th class="r">長度</th></tr></thead><tbody>${log.map(x => `<tr><td class="num soft">${clock(x.start)}–${clock(x.end)}</td><td>${x.kind !== 'active' ? `<span class="soft">${x.kind === 'idle' ? '閒置' : '暫停記錄'}</span>` : `<div class="name">${x.domain ? mono(x.name) : appIcon(x.app, x.name)}<span class="cut" title="${esc(x.title)}">${esc(x.name)}${x.title ? `<span class="soft">　${esc(x.title)}</span>` : ''}</span></div>`}</td><td>${x.cat ? `<div class="name" style="gap:8px">${sw(cat(x.cat).color)}<span class="cut">${esc(cat(x.cat).name)}</span></div>` : ''}</td><td class="num r">${human(x.end - x.start)}</td></tr>`).join('')}</tbody></table></section></div>`;
  },
  async items() {
    const [a, b] = range(), d = await py('items', a, b); await loadIcons(d.apps.map(x => x.key));
    let list = [...d.apps.map(x => ({...x, m:'app'})), ...d.sites.map(x => ({...x, m:'site'}))].sort((x, y) => y.sec - x.sec);
    const none = list.filter(x => x.cat === 'other').length;
    if (S.tab === 'none') list = list.filter(x => x.cat === 'other'); else if (S.tab !== 'all') list = list.filter(x => x.m === S.tab);
    const q = S.q.toLowerCase(); if (q) list = list.filter(x => (x.name + ' ' + x.key).toLowerCase().includes(q));
    return `<div class="wrap">${head('應用程式與網站', rangeBar())}
    <section class="panel"><div class="head"><div class="seg" role="group" aria-label="篩選">${[['all','全部'],['app','應用程式'],['site','網站'],['none',`未分類 ${none}`]].map(([k, n]) => `<button data-act="tab" data-k="${k}" aria-pressed="${S.tab === k}">${n}</button>`).join('')}</div>
      <input id="q" type="search" data-q="q" placeholder="搜尋名稱或網址" aria-label="搜尋名稱或網址" value="${esc(S.q)}" style="width:220px;margin-left:auto"><button class="btn" data-act="csv">匯出 CSV</button></div>
      ${list.length ? `<table class="fixed"><colgroup><col><col style="width:190px"><col style="width:120px"><col style="width:64px"></colgroup><thead><tr><th>名稱</th><th>類別</th><th class="r">時間</th><th class="r">占比</th></tr></thead><tbody>${list.map(x => `<tr><td><div class="name">${x.m === 'app' ? appIcon(x.key, x.name) : mono(x.name)}<span class="cut" title="${esc(x.key)}">${esc(x.name)}</span></div></td><td>${st.manager ? picker('assign', x.mixed ? '多個類別' : cat(x.cat).name, `data-m="${x.m}" data-key="${esc(x.key)}" data-cat="${x.mixed ? '' : x.cat}"`, x.mixed ? 0 : cat(x.cat).color, 'bare') : `<div class="name" style="gap:8px">${sw(x.mixed ? 0 : cat(x.cat).color)}${x.mixed ? '多個類別' : esc(cat(x.cat).name)}</div>`}</td><td class="num r">${human(x.sec)}</td><td class="num r">${pct(x.share)}</td></tr>`).join('')}</tbody></table><p class="soft" style="margin-top:12px">瀏覽器的時間同時列在瀏覽器與各網站，因此兩者的占比不相加。</p>` : d.active ? '<div class="empty"><b>沒有符合的項目</b><span>試試其他關鍵字或篩選條件。</span></div>' : nothing()}</section></div>`;
  },
  async team() {
    const sh = st.settings.share;
    if (!sh.folder) return `<div class="wrap">${head('單位總覽')}<section class="panel"><div class="empty"><b>尚未設定共用資料夾</b><span>每台電腦把每日摘要寫入同一個資料夾，這裡就能比較整個單位的工時占比。</span><button class="btn main" data-act="go" data-page="settings">前往設定</button></div></section></div>`;
    const [a, b] = range(); let d; try { d = await py('team', a, b); } catch (e) { return `<div class="wrap">${head('單位總覽', rangeBar())}<section class="panel"><div class="empty"><b>${esc(e.message)}</b><button class="btn" data-act="go" data-page="settings">檢查設定</button></div></section></div>`; }
    const people = d.people.filter(p => p.active), all = {};
    people.forEach(p => p.cats.forEach(c => (all[c.name] ??= {...c, sec:0}).sec += c.sec));
    const order = c => { const i = st.categories.findIndex(x => x.name === c.name); return i < 0 ? 99 : i; }, sorted = l => l.filter(c => c.sec > 0).sort((x, y) => order(x) - order(y));
    const total = people.reduce((n, p) => n + p.active, 0), cats = sorted(Object.values(all));
    const core = p => p.cats.filter(c => c.kind === 'core').reduce((n, c) => n + c.sec, 0) / p.active;
    return `<div class="wrap">${head('單位總覽', rangeBar())}${total ? `<section class="panel"><h2>${people.length} 人合計 ${human(total)}</h2>${split(cats, cats.reduce((n, c) => n + c.sec, 0))}<div class="legend">${[...cats].sort((x, y) => y.sec - x.sec).map(c => `<div>${sw(c.color)}<span class="cut">${esc(c.name)}</span><span class="num soft">${human(c.sec)}</span><span class="num r">${pct(c.sec / total)}</span></div>`).join('')}</div></section>
    <section class="panel"><h2>人員</h2><table class="fixed"><colgroup><col style="width:20%"><col><col style="width:112px"><col style="width:76px"><col style="width:22%"></colgroup><thead><tr><th>姓名</th><th>類別占比</th><th class="r">使用時間</th><th class="r">核心工作</th><th>主要應用程式</th></tr></thead><tbody>${people.map(p => `<tr><td title="${dayName(iso(new Date(p.updated * 1000)))} ${clock(p.updated)} 更新"><div class="cut">${esc(p.name)}</div><div class="cut soft" style="font-size:13px">${esc(p.machine)}</div></td><td>${split(sorted(p.cats), p.active, true)}</td><td class="num r">${human(p.active)}</td><td class="num r">${pct(core(p))}</td><td class="cut soft">${esc(p.apps.join('、'))}</td></tr>`).join('')}</tbody></table></section>` : `<section class="panel"><div class="empty"><b>這段期間沒有人員資料</b><span>請確認各台電腦已開啟「分享每日摘要」。</span></div></section>`}
    ${d.broken.length ? `<p class="soft">有 ${d.broken.length} 個檔案無法讀取：${esc(d.broken.join('、'))}</p>` : ''}</div>`;
  },
  async rules() {
    const rules = await py('rules'), ro = !st.manager, q = S.ruleQ.toLowerCase();
    if (!st.categories.some(c => c.id === S.rule.cat)) S.rule.cat = st.categories[0].id;
    if (!ro) S.sug = await py('suggestions');
    const list = rules.filter(r => !q || (r.pattern + ' ' + cat(r.category).name).toLowerCase().includes(q)).sort((x, y) => st.categories.findIndex(c => c.id === x.category) - st.categories.findIndex(c => c.id === y.category) || x.match.localeCompare(y.match));
    return `<div class="wrap">${head('分類規則', ro ? '' : '<button class="btn" data-act="importCfg">匯入</button><button class="btn" data-act="exportCfg">匯出</button>')}
    <section class="panel"><div class="head"><h2>類別</h2>${ro ? '' : `<button class="btn" data-act="cat">${I('plus')}新增類別</button>`}</div><div class="cats">${st.categories.map(c => `<button data-act="cat" data-id="${c.id}" ${ro ? 'disabled' : ''}>${sw(c.color)}<span class="cut">${esc(c.name)}</span><span class="soft">${KIND[c.kind]}</span></button>`).join('')}</div></section>
    ${ro ? '' : `<section class="panel"><h2>新增規則</h2><form class="form" data-form="rule">${picker('ruleMatch', MATCH[S.rule.match], 'type="button"')}<input id="pattern" autocomplete="off" list="known" aria-label="比對內容" placeholder="${{site:'例如 portal.company.com 或 *.company.com', app:'例如 SAPgui.exe 或 SAP*', title:'標題中的文字，例如 週報'}[S.rule.match]}">${picker('ruleCat', cat(S.rule.cat).name, 'type="button"', cat(S.rule.cat).color)}<button class="btn main">加入</button></form><datalist id="known">${(S.sug[S.rule.match] || []).map(o => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('')}</datalist><p class="soft" id="hit" style="margin-top:10px">同時符合多條時，依網站、視窗標題、應用程式的順序採用。新規則也會套用到過去的紀錄。</p></section>`}
    <section class="panel"><div class="head"><h2>${rules.length} 條規則</h2><input id="rq" type="search" data-q="ruleQ" placeholder="搜尋規則" aria-label="搜尋規則" value="${esc(S.ruleQ)}" style="width:220px"></div>
    ${list.length ? `<table class="fixed"><colgroup><col style="width:120px"><col><col style="width:200px">${ro ? '' : '<col style="width:44px">'}</colgroup><thead><tr><th>比對</th><th>內容</th><th>類別</th>${ro ? '' : '<th></th>'}</tr></thead><tbody>${list.map(r => `<tr><td class="soft">${MATCH[r.match]}</td><td class="cut" title="${esc(r.pattern)}">${esc(r.pattern)}</td><td>${ro ? `<div class="name" style="gap:8px">${sw(cat(r.category).color)}${esc(cat(r.category).name)}</div>` : picker('ruleMove', cat(r.category).name, `data-id="${r.id}" data-m="${r.match}" data-key="${esc(r.pattern)}" data-cat="${r.category}"`, cat(r.category).color, 'bare')}</td>${ro ? '' : `<td><button class="ghost" data-act="ruleDel" data-id="${r.id}" aria-label="刪除規則 ${esc(r.pattern)}">${I('trash')}</button></td>`}</tr>`).join('')}</tbody></table>` : '<div class="empty"><b>沒有符合的規則</b></div>'}</section></div>`;
  },
  async reports() {
    const m = st.settings.mail, log = await py('mail_log');
    return `<div class="wrap narrow">${head('報表寄送', '<button class="btn" data-act="preview">預覽</button><button class="btn main" data-act="send">立即寄送</button>')}
    <section class="panel"><h2>內容與排程</h2>
      ${set('收件人', '以這台電腦上已登入的 Outlook 寄出，多個地址以逗號分隔', field('mail.recipients', 'manager@company.com'))}
      ${set('報表期間', '', choice('mail.period', {today:'當天', yesterday:'前一天', week:'近 7 天'}))}
      ${set('附上 CSV 明細', '可用 Excel 開啟，含每日各應用程式與網站的分鐘數', toggle('mail.attach_csv'))}
      ${set('自動寄送', '電腦在排定時間關機時，當天開機後補寄。建議保持 Outlook 開啟', toggle('mail.enabled'))}
      ${m.enabled ? set('寄送時間', '', `${choice('mail.freq', {daily:'每天', weekly:'每週'})}${m.freq === 'weekly' ? choice('mail.weekday', Object.fromEntries(WEEK.map((w, i) => [i, '星期' + w]))) : ''}${field('mail.time', '', 'time')}`) : ''}</section>
    <section class="panel"><h2>寄送紀錄</h2>${log.length ? `<table><tbody>${log.map(l => `<tr><td class="num soft" style="width:150px">${dayName(iso(new Date(l.at * 1000)))} ${clock(l.at)}</td><td style="width:64px">${l.ok ? '成功' : '失敗'}</td><td>${esc(l.detail)}</td></tr>`).join('')}</tbody></table>` : '<p class="soft">還沒有寄送過報表。</p>'}</section></div>`;
  },
  async settings() {
    const p = st.settings.privacy, sh = st.settings.share;
    return `<div class="wrap narrow">${head('設定')}
    <section class="panel"><h2>一般</h2>
      ${set('顯示名稱', '出現在報表與單位總覽', field('general.display_name', '例如 王小明'))}
      ${set('外觀', '', choice('general.theme', {system:'跟隨系統', light:'淺色', dark:'深色'}))}
      ${set('登入 Windows 時啟動', '在背景啟動，只出現通知區域圖示', `<button class="switch" role="switch" aria-checked="${st.autostart}" data-act="autostart" aria-label="登入 Windows 時啟動"></button>`)}
      ${set('閒置判定', '超過這段時間沒有鍵盤或滑鼠操作，就不計入使用時間', field('general.idle_minutes', '', 'number') + '分鐘')}</section>
    <section class="panel"><h2>主管權限</h2>
      ${set(st.has_pin ? '主管密碼已設定' : '主管密碼', st.has_pin ? '一般使用者只能看到下方允許的內容' : '設定後，一般使用者只能看到下方允許的內容', st.has_pin ? '<button class="btn" data-act="pin">變更</button><button class="btn danger" data-act="pinOff">移除</button>' : '<button class="btn main" data-act="pin">設定密碼</button>')}
      ${[['overview','查看總覽'],['timeline','查看時間軸'],['items','查看與匯出應用程式與網站'],['rules','查看分類規則','只能查看，不能修改'],['pause','暫停記錄','暫停的時段會標示在時間軸與報表'],['quit','結束 WorkLens']].map(([k, n, d]) => set(n, d || '', toggle('perms.' + k))).join('')}</section>
    <section class="panel"><h2>記錄範圍</h2>
      ${set('記錄視窗標題', '用於標題規則與時間軸，可能包含文件名稱或郵件主旨', toggle('privacy.titles'))}
      ${set('網址', '不論哪一種，問號後的參數都不會記錄', choice('privacy.url', {domain:'只記錄網域', path:'網域與路徑'}))}
      ${set('不記錄的項目', '程式名稱或網域，以逗號分隔。只累計時間，不留下名稱', `<input data-list="privacy.exclude" value="${esc(p.exclude.join(', '))}" placeholder="例如 ebank.com, KeePass.exe" aria-label="不記錄的項目">`)}
      ${set('只在工作時間記錄', '', toggle('privacy.worktime_only'))}
      ${p.worktime_only ? set('工作時間', '', field('privacy.work_start', '', 'time') + '至' + field('privacy.work_end', '', 'time')) + set('工作日', '', `<div class="dayset">${WEEK.map((w, i) => `<button data-act="workday" data-k="${i}" aria-pressed="${p.work_days.includes(i)}" aria-label="星期${w}">${w}</button>`).join('')}</div>`) : ''}
      ${set('保留期限', '超過的紀錄會自動刪除，填 0 表示永久保留', field('privacy.retention_days', '', 'number') + '天')}</section>
    <section class="panel"><h2>單位共用</h2>
      ${set('共用資料夾', '各台電腦都能存取的網路位置', `${field('share.folder', '\\\\server\\worklens')}<button class="btn" data-act="folder">瀏覽</button>`)}
      ${set('分享每日摘要', `每 10 分鐘寫入各類別與前 10 名應用程式的時間，不含視窗標題與網站${st.last_sync ? `。上次同步 ${dayName(iso(new Date(st.last_sync * 1000)))} ${clock(st.last_sync)}` : ''}`, `${sh.enabled ? '<button class="btn" data-act="sync">立即同步</button>' : ''}${toggle('share.enabled')}`)}
      ${set('套用單位的分類規則', '同步時以共用資料夾中的規則取代這台電腦的規則', toggle('share.follow_rules'))}
      ${set('發布這台電腦的規則', '提供給其他電腦套用', '<button class="btn" data-act="publish">發布</button>')}</section></div>`;
  },
  async notice() { return `<div class="wrap narrow">${head('記錄說明')}<section class="panel">${noticeText()}</section></div>`; }
};
function noticeText() {
  const p = st.privacy, d = st.discloses;
  return `<div class="notice"><p>WorkLens 會記錄這台電腦的使用時間，用來了解工時分配。記錄期間，通知區域一定會顯示圖示。</p>
  <div><h2>會記錄</h2><ul><li>正在使用的應用程式與使用時間</li><li>瀏覽器正在顯示的${p.url === 'path' ? '網站與頁面路徑' : '網站網域'}，包含無痕視窗</li>${p.titles ? '<li>視窗標題，可能包含文件名稱或郵件主旨</li>' : ''}<li>超過 ${st.idle_minutes} 分鐘沒有操作的閒置時間</li></ul></div>
  <div><h2>不會記錄</h2><ul><li>鍵盤輸入內容、密碼與剪貼簿</li><li>螢幕畫面、鏡頭與麥克風</li><li>文件、郵件與訊息的內文</li>${p.titles ? '' : '<li>視窗標題</li>'}</ul></div>
  <div><h2>記錄時段</h2><p>${p.worktime_only ? `星期${p.work_days.map(i => WEEK[i]).join('、')}的 ${esc(p.work_start)} 至 ${esc(p.work_end)}` : '程式執行期間的所有時段'}</p></div>
  <div><h2>資料去向</h2><p>紀錄存在這台電腦，${p.retention_days ? `保留 ${p.retention_days} 天` : '永久保留'}。${d.mail ? `報表會自動寄給 ${esc(d.recipients)}。` : '目前沒有自動寄送報表。'}${d.share ? `每日摘要會寫入 ${esc(d.folder)}。` : ''}</p></div></div>`;
}

// ---------- form helpers ----------
const val = k => { const [a, b] = k.split('.'); return st.settings[a][b]; };
const set = (label, desc, ctl) => `<div class="set"><div><div>${label}</div>${desc ? `<p>${desc}</p>` : ''}</div><div class="ctl">${ctl}</div></div>`;
const LABEL = {'mail.recipients':'收件人','mail.time':'寄送時間','general.display_name':'顯示名稱','general.idle_minutes':'閒置分鐘數','privacy.work_start':'開始時間','privacy.work_end':'結束時間','privacy.retention_days':'保留天數','share.folder':'共用資料夾',
  'mail.attach_csv':'附上 CSV 明細','mail.enabled':'自動寄送','perms.overview':'查看總覽','perms.timeline':'查看時間軸','perms.items':'查看應用程式與網站','perms.rules':'查看分類規則','perms.pause':'暫停記錄','perms.quit':'結束 WorkLens','privacy.titles':'記錄視窗標題','privacy.worktime_only':'只在工作時間記錄','share.enabled':'分享每日摘要','share.follow_rules':'套用單位的分類規則'};
const field = (k, hint, type = 'text') => `<input id="f-${k.replace('.', '-')}" type="${type}" data-set="${k}" value="${esc(val(k))}" placeholder="${esc(hint)}" aria-label="${LABEL[k]}" class="${type === 'text' ? '' : 's'}" autocomplete="off">`;
const toggle = k => `<button class="switch" role="switch" id="t-${k.replace('.', '-')}" aria-checked="${val(k)}" data-act="toggle" data-k="${k}" aria-label="${LABEL[k]}"></button>`;
const choice = (k, opts) => picker('choice', opts[val(k)], `id="c-${k.replace('.', '-')}" data-k="${k}" data-opts="${esc(JSON.stringify(opts))}"`);
async function save(k, v) {
  const [a, b] = k.split('.');
  try { await py('save_settings', a, {[b]: v}); } finally { await refresh(); }
  await render();
}
function editCategory(id) {
  const c = id ? {...cat(id)} : {name:'', color:1, kind:'core', keep:0}, fixed = id === 'other';
  const d = dialog(`<h2>${id ? '編輯類別' : '新增類別'}</h2><form><div class="fields"><label>名稱<input maxlength="30" value="${esc(c.name)}" required></label>
    <div><div style="margin-bottom:8px">顏色</div><div class="swatches">${[1,2,3,4,5,6,7,8,0].map(i => `<button type="button" data-c="${i}" aria-label="${['灰','藍','橘','青','黃','粉紅','綠','紫','紅'][i]}色" aria-pressed="${i === c.color}" style="background:var(--c${i})"></button>`).join('')}</div></div>
    <div class="line"><span>工作性質</span>${picker('x', KIND[c.kind], 'type="button" data-kind')}</div>
    <div class="line"><div>沒有操作時仍計入<p class="soft" style="font-size:13px">適合會議或觀看教學影片</p></div><button type="button" class="switch" role="switch" aria-checked="${!!c.keep}" aria-label="沒有操作時仍計入"></button></div></div>
    <p class="err" role="alert"></p><div class="actions">${id && !fixed ? '<button type="button" class="btn danger" data-del style="margin-right:auto">刪除</button>' : ''}<button type="button" class="btn" data-no>取消</button><button class="btn main">儲存</button></div></form>`);
  d.querySelectorAll('[data-c]').forEach(b => b.onclick = () => { c.color = +b.dataset.c; d.querySelectorAll('[data-c]').forEach(x => x.setAttribute('aria-pressed', x === b)); });
  const k = d.querySelector('[data-kind]'); k.onclick = e => { e.stopPropagation(); menu(k, Object.entries(KIND).map(([value, label]) => ({value, label})), c.kind, v => { c.kind = v; k.querySelector('.cut').textContent = KIND[v]; }); };
  const s = d.querySelector('.switch'); s.onclick = () => { c.keep = !c.keep; s.setAttribute('aria-checked', !!c.keep); };
  d.querySelector('[data-no]').onclick = closeDialog;
  if (id && !fixed) d.querySelector('[data-del]').onclick = () => confirmBox(`刪除「${c.name}」？`, '這個類別的規則也會一併刪除，相關時間會變成未分類。使用紀錄不受影響。', '刪除類別', async () => { await py('delete_category', id); await refresh(); await render(); });
  d.querySelector('form').onsubmit = async e => { e.preventDefault(); c.name = d.querySelector('input').value;
    try { await py('save_category', {id: id || null, name:c.name, color:c.color, kind:c.kind, keep:!!c.keep}); closeDialog(); await refresh(); await render(); } catch (x) { d.querySelector('.err').textContent = x.message; } };
}

// ---------- actions ----------
const acts = {
  go: el => route(el.dataset.page),
  preset: el => { S.preset = el.dataset.k; return render(); },
  bucket: el => { S.bucket = el.dataset.k; return render(); },
  tab: el => { S.tab = el.dataset.k; return render(); },
  day: el => { S.day = el.dataset.k; return render(); },
  step: el => { const [a, b] = range(), n = Math.round((new Date(b + 'T12:00') - new Date(a + 'T12:00')) / 864e5) + 1; let f = addDays(a, n * el.dataset.n), l = addDays(b, n * el.dataset.n);
    if (l > today()) { l = today(); f = addDays(l, 1 - n); } S.preset = f === l && l === today() ? 'today' : 'custom'; S.first = f; S.last = l; return render(); },
  custom: el => { if (onMenuClose === el) return closeMenu(); const [a, b] = range(), m = openPop(el, `<form class="pad"><label>開始<input type="date" value="${a}" max="${today()}" required></label><label>結束<input type="date" value="${b}" max="${today()}" required></label><button>套用</button></form>`);
    m.querySelector('form').onsubmit = e => { e.preventDefault(); const v = [...m.querySelectorAll('input')].map(i => i.value).sort(); [S.first, S.last] = v; S.preset = 'custom'; closeMenu(); render(); }; m.querySelector('input').focus(); },
  pause: el => menu(el, [[15,'15 分鐘'],[30,'30 分鐘'],[60,'1 小時'],[0,'直到手動繼續']].map(([value, label]) => ({value, label})), null, async v => { await py('pause', v); await refresh(); }),
  resume: async () => { await py('resume'); await refresh(); },
  lock: async () => { if (st.manager) { await py('lock'); await refresh(); return route(); } askPin(); },
  csv: async () => { const p = await py('export_csv', ...range()); if (p) toast('已匯出至 ' + p); },
  assign: el => menu(el, catItems(), el.dataset.cat, async v => { await py('assign', el.dataset.m, el.dataset.key, v); await render(); toast(`${el.dataset.key} 已歸類為${cat(v).name}`); }),
  cat: el => editCategory(el.dataset.id),
  ruleMatch: el => menu(el, Object.entries(MATCH).map(([value, label]) => ({value, label})), S.rule.match, v => { S.rule.match = v; return render(); }),
  ruleCat: el => menu(el, catItems(), S.rule.cat, v => { S.rule.cat = v; const t = $('#pattern').value; return render().then(() => { $('#pattern').value = t; testRule(); }); }),
  ruleMove: el => menu(el, catItems(), el.dataset.cat, async v => { await py('save_rule', el.dataset.m, el.dataset.key, v, +el.dataset.id); await render(); }),
  ruleDel: async el => { await py('delete_rule', +el.dataset.id); await render(); toast('已刪除規則'); },
  exportCfg: async () => { const p = await py('export_config'); if (p) toast('已匯出至 ' + p); },
  importCfg: () => confirmBox('匯入分類設定？', '匯入檔案會取代目前所有類別與規則。建議先匯出一份備份。', '選擇檔案', async () => { const r = await py('import_config'); if (r) { await refresh(); await render(); setTimeout(() => toast(`已匯入 ${r.categories} 個類別、${r.rules} 條規則`)); } }),
  toggle: el => save(el.dataset.k, !val(el.dataset.k)),
  choice: el => { const o = JSON.parse(el.dataset.opts), k = el.dataset.k, num = typeof val(k) === 'number'; menu(el, Object.entries(o).map(([v, label]) => ({value:num ? +v : v, label})), val(k), v => save(k, v)); },
  autostart: async () => { await py('set_autostart', !st.autostart); await refresh(); await render(); },
  workday: el => { const d = val('privacy.work_days'), k = +el.dataset.k; return save('privacy.work_days', d.includes(k) ? d.filter(x => x !== k) : [...d, k].sort()); },
  folder: async () => { const p = await py('pick_folder'); if (p) await save('share.folder', p); },
  sync: async () => { await py('sync_now'); await refresh(); await render(); toast('已同步'); },
  publish: async () => { await py('publish_rules'); toast('已發布分類規則'); },
  pin: () => { const d = dialog(`<h2>設定主管密碼</h2><form><p class="soft">忘記密碼無法找回，請妥善保存。</p><div class="fields"><label>新密碼，至少 6 個字元<input type="password" autocomplete="new-password" minlength="6" required></label><label>再輸入一次<input type="password" autocomplete="new-password" required></label></div><p class="err" role="alert"></p><div class="actions"><button type="button" class="btn" data-no>取消</button><button class="btn main">儲存</button></div></form>`);
    const [a, b] = d.querySelectorAll('input'); a.focus(); d.querySelector('[data-no]').onclick = closeDialog;
    d.querySelector('form').onsubmit = async e => { e.preventDefault(); const er = d.querySelector('.err'); if (a.value !== b.value) return er.textContent = '兩次輸入的密碼不同'; try { await py('set_pin', a.value); closeDialog(); await refresh(); await render(); toast('主管密碼已設定'); } catch (x) { er.textContent = x.message; } }; },
  pinOff: () => confirmBox('移除主管密碼？', '移除後，任何使用這台電腦的人都能查看所有紀錄並修改設定。', '移除密碼', async () => { await py('set_pin', ''); await refresh(); await render(); }),
  preview: async () => { const html = await py('preview_report'); const d = dialog('<h2>報表預覽</h2><iframe sandbox="" title="報表預覽"></iframe><div class="actions"><button class="btn main" data-no>關閉</button></div>', true); d.querySelector('iframe').srcdoc = html; d.querySelector('[data-no]').onclick = closeDialog; },
  send: async el => { el.disabled = true; el.textContent = '寄送中…'; try { const to = await py('send_report'); toast('已交由 Outlook 寄給 ' + to.join('、')); } finally { await render(); } }
};
let testTimer;
function testRule() {
  clearTimeout(testTimer); const v = $('#pattern').value.trim(), m = S.rule.match;
  testTimer = setTimeout(guard(async () => { if (!v || !$('#hit')) return; const r = await py('test_rule', m, v); if ($('#hit') && $('#pattern').value.trim() === v) $('#hit').textContent = r.sec ? `近 30 天符合 ${human(r.sec)}：${r.names.join('、')}` : '近 30 天沒有符合的紀錄，仍可加入。'; }), 250);
}
const onClick = guard(async e => {
  const el = e.target.closest('[data-act]');
  if (!$('#menu').hidden && !e.target.closest('#menu') && (!el || el !== onMenuClose)) closeMenu();
  if (el && acts[el.dataset.act]) await acts[el.dataset.act](el);
});
document.addEventListener('click', onClick);
document.addEventListener('change', guard(async e => {
  const t = e.target;
  if (t.dataset.set) await save(t.dataset.set, t.value);
  else if (t.dataset.list) await save(t.dataset.list, t.value.split(/[,，\n]/).map(x => x.trim()).filter(Boolean));
}));
let qTimer;
document.addEventListener('input', e => { if (e.target.dataset.q) { S[e.target.dataset.q] = e.target.value; clearTimeout(qTimer); qTimer = setTimeout(() => { if (!e.isComposing) render(); }, 180); } if (e.target.id === 'pattern') testRule(); });
document.addEventListener('submit', guard(async e => { if (e.target.dataset.form !== 'rule') return; e.preventDefault(); await py('save_rule', S.rule.match, $('#pattern').value, S.rule.cat); $('#pattern').value = ''; await render(); toast('已加入規則'); }));
document.addEventListener('keydown', e => {
  const m = $('#menu'); if (m.hidden) return;
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
  const b = [...m.querySelectorAll('button[role]')], i = b.indexOf(document.activeElement);
  if (b.length && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); b[(i + (e.key === 'ArrowDown' ? 1 : b.length - 1)) % b.length].focus(); }
}, true);
function showTip(e) {
  const c = e.target.closest?.('[data-col]'), t = e.target.closest?.('[data-tip]');
  const html = c && chart ? colTip(+c.dataset.col) : t ? JSON.parse(t.dataset.tip).map((x, i) => i ? `<span class="soft">${esc(x)}</span>` : `<b>${esc(x)}</b><br>`).join('') : '';
  if (!html) return $('#tip').hidden = true;
  const r = e.target.getBoundingClientRect(); tip(e.type === 'focusin' ? {x:r.x, y:r.y + 20} : {x:e.clientX, y:e.clientY}, html);
}
document.addEventListener('mousemove', showTip); document.addEventListener('focusin', showTip);
document.addEventListener('mouseleave', () => $('#tip').hidden = true);
$('#main').addEventListener('scroll', () => { $('#tip').hidden = true; if (onMenuClose && $('#main').contains(onMenuClose)) closeMenu(); });
addEventListener('resize', () => { closeMenu(); draw(); });

// ---------- start ----------
let ticksDone = 0;
async function tick() {
  if (document.hidden || $('#dialog').open) return;
  const was = st.manager; if (!$('#side').contains(onMenuClose)) await refresh();
  if (was !== st.manager) return route();
  if (++ticksDone % 5 === 0 && ['overview', 'timeline'].includes(S.page) && !onMenuClose && range()[1] === today()) await render();
}
async function start() {
  await refresh(); await route('overview');
  if (!st.acknowledged) {
    const d = dialog(`<h2>這台電腦會記錄使用時間</h2>${noticeText()}<div class="actions" style="margin-top:24px"><button class="btn main">我了解</button></div>`);
    d.oncancel = e => e.preventDefault(); d.querySelector('.actions button').onclick = guard(async () => { await py('acknowledge'); closeDialog(); await refresh(); });
  }
  setInterval(() => tick().catch(() => {}), 3000);
}
if (window.pywebview && window.pywebview.api && window.pywebview.api.state) guard(start)(); else addEventListener('pywebviewready', guard(start), {once:true});
return {requestQuit: () => askPin(() => py('quit'))};
})();
