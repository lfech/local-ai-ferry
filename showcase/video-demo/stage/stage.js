const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const state = {
  scene: 'intro',
  run: 0,
  timers: new Set(),
  cx: 960,
  cy: 540,
  cursorVisible: false,
  explicit: false
};

function pad2(n) { return String(n).padStart(2, '0'); }
function wait(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
function later(fn, ms) {
  const run = state.run;
  const t = setTimeout(() => { state.timers.delete(t); if (run === state.run) fn(); }, ms);
  state.timers.add(t);
  return t;
}
function clearTimers() {
  state.run++;
  for (const t of state.timers) clearTimeout(t);
  state.timers.clear();
}

/* ---------- cursor ---------- */
function showCursor(v = true) {
  state.cursorVisible = v;
  $('#cursor').classList.toggle('visible', v);
}
function cursorTo(x, y, instant = false) {
  const c = $('#cursor');
  if (instant) {
    c.style.transition = 'none';
    state.cx = x; state.cy = y;
    c.style.transform = `translate(${x - 3}px, ${y - 3}px)`;
    c.classList.add('visible');
    requestAnimationFrame(() => { setTimeout(() => { c.style.transition = ''; }, 20); });
  } else {
    c.style.transition = '';
    state.cx = x; state.cy = y;
    c.style.transform = `translate(${x - 3}px, ${y - 3}px)`;
    c.classList.add('visible');
  }
  state.cursorVisible = true;
}
function clickAt(x, y) {
  const c = $('#cursor');
  c.classList.add('press');
  setTimeout(() => c.classList.remove('press'), 150);
  const r = document.createElement('div');
  r.className = 'ripple';
  r.style.left = x + 'px';
  r.style.top = y + 'px';
  $('#stage').appendChild(r);
  setTimeout(() => r.remove(), 620);
}

/* ---------- terminal ---------- */
// The output of `loaf run` as cli.py prints it: the status line of the plan step, then print_ready() and the hint.
const PS1 = '<span class="term-ps1"><span class="v">(.venv) </span><span class="u">anna@workstation</span>:<span class="p">~/local-ai-ferry</span>$ </span>';
const RUN_OUTPUT = [
  { html: 'Ready, offline:' },
  { html: '<span class="term-ready">  Luntu  http://localhost:3002/luntu/</span>' },
  { html: 'Open Luntu to build images, download models and start the services, or use the same commands here: loaf run all' }
];

function termLine(cls, html) {
  const row = document.createElement('div');
  row.className = 'term-line ' + cls;
  row.innerHTML = html;
  $('#term-body').appendChild(row);
  requestAnimationFrame(() => row.classList.add('show'));
  return row;
}

async function typeCommand(text, alive) {
  const row = termLine('cmd', PS1 + '<span class="term-cmd"></span><span class="term-cursor"></span>');
  const cmd = row.querySelector('.term-cmd');
  await wait(380);
  for (const ch of text) {
    if (!alive()) return null;
    cmd.textContent += ch;
    await wait(62);
  }
  await wait(300);
  row.querySelector('.term-cursor')?.remove();
  return row;
}

async function playTerminal() {
  clearTimers();
  const run = state.run;
  hideCursorNow();
  const body = $('#term-body');
  body.innerHTML = '';
  body.classList.remove('done');
  const alive = () => state.run === run;
  await wait(200);
  if (!alive()) return;
  if (!(await typeCommand('loaf run', alive))) return;
  const status = termLine('out', 'Start Luntu: <span class="term-work">[working]</span> <span class="term-dim">1s</span>');
  for (const t of [2, 3]) {
    await wait(380);
    if (!alive()) return;
    status.innerHTML = `Start Luntu: <span class="term-work">[working]</span> <span class="term-dim">${t}s</span>`;
  }
  await wait(300);
  if (!alive()) return;
  status.innerHTML = 'Start Luntu: <span class="term-ok">[ok]</span>';
  for (const line of RUN_OUTPUT) {
    await wait(110);
    if (!alive()) return;
    termLine('out', line.html);
  }
  await wait(160);
  if (!alive()) return;
  termLine('cmd', PS1 + '<span class="term-cursor"></span>');
  body.classList.add('done');
}

/* ---------- chat (Open WebUI mock-up) ---------- */
const CHAT_MODEL = 'qwen3-4b-pcb-assistant:latest';
const BASE_CHAT_MODEL = 'granite-4.0-h-350m:latest';
const OW_LOGO = 'assets/open-webui/favicon.png';
const PROMPT = 'What copper clearance should I use for a 3.3 V signal on a standard 4-layer board?';
const ANSWER = [
  ['For '], ['a '], ['standard '], ['4-layer '], ['board '], ['with '], ['1 oz '], ['copper, '], ['keep '], ['at '], ['least '],
  ['6 mil (0.15 mm)', true], [' between '], ['a '], ['3.3 V '], ['signal '], ['and '], ['adjacent '], ['copper. '],
  ['Use '], ['8–10 mil', true], [' near '], ['board '], ['edges '], ['or '], ['higher '], ['voltages. '],
  ['A '], ['continuous '], ['ground '], ['plane '], ['on '], ['layer 2 '], ['keeps '], ['the '], ['return '], ['path '], ['short.']
];
const ACTIONS = '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="11" height="11" rx="2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M5 15V6a1 1 0 0 1 1-1h9" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>'
  + '<svg viewBox="0 0 24 24"><path d="M16.9 3.6a2 2 0 0 1 2.8 2.8L8.5 17.6 4.5 18.8l1.2-4z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>'
  + '<svg viewBox="0 0 24 24"><path d="M7 11v8H4v-8zM7 11l4-7a2 2 0 0 1 2 2v4h5a2 2 0 0 1 2 2.3l-1.2 6A2 2 0 0 1 16.8 20H7" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>'
  + '<svg viewBox="0 0 24 24"><path d="M19 12a7 7 0 1 1-2.1-5M19 4v4h-4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';

function center(el) {
  const r = el.getBoundingClientRect();
  return [r.left + r.width / 2, r.top + r.height / 2];
}

function setChatModel(name) {
  $('#model-current').textContent = name;
  $('#hello-model').textContent = name;
}

function resetChat() {
  clearTimers();
  $('#messages').innerHTML = '';
  $('#chat-empty').classList.remove('hide');
  $('#ow-main').classList.remove('has-messages');
  $('#ow-chat-new').textContent = 'New Chat';
  const composer = $('#chat-composer');
  composer.classList.remove('hot', 'typing', 'has-text');
  $('#composer-text').textContent = '';
  $('#model-picker').classList.remove('hot');
  $('#model-menu').classList.remove('open');
  $$('.mm-option').forEach((o) => o.classList.remove('hot'));
  setChatModel(BASE_CHAT_MODEL);
  $('#send-btn').classList.remove('hot');
}

async function playChat() {
  resetChat();
  const run = state.run;
  const alive = () => state.run === run;
  const picker = $('#model-picker');
  const menu = $('#model-menu');
  const option = $(`.mm-option[data-model="${CHAT_MODEL}"]`);
  const composer = $('#chat-composer');
  const composerText = $('#composer-text');
  const send = $('#send-btn');

  const pp = center(picker);
  cursorTo(pp[0] + 60, pp[1] + 70, true);
  await wait(300);
  if (!alive()) return;
  cursorTo(pp[0], pp[1]);
  await wait(420);
  if (!alive()) return;
  clickAt(pp[0], pp[1]);
  picker.classList.add('hot');
  menu.classList.add('open');
  await wait(480);
  if (!alive()) return;
  const op = center(option);
  cursorTo(op[0], op[1]);
  await wait(480);
  if (!alive()) return;
  option.classList.add('hot');
  await wait(160);
  clickAt(op[0], op[1]);
  setChatModel(CHAT_MODEL);
  await wait(200);
  if (!alive()) return;
  menu.classList.remove('open');
  picker.classList.remove('hot');
  await wait(380);
  if (!alive()) return;
  const cp = center(composer);
  cursorTo(cp[0], cp[1]);
  await wait(420);
  if (!alive()) return;
  clickAt(cp[0], cp[1]);
  composer.classList.add('hot', 'typing');
  await wait(140);
  for (const ch of PROMPT) {
    if (!alive()) return;
    composerText.textContent += ch;
    composer.classList.add('has-text');
    await wait(14);
  }
  await wait(200);
  if (!alive()) return;
  const sp = center(send);
  cursorTo(sp[0], sp[1]);
  await wait(300);
  if (!alive()) return;
  clickAt(sp[0], sp[1]);
  send.classList.add('hot');
  const promptText = composerText.textContent;
  await wait(160);
  if (!alive()) return;
  composerText.textContent = '';
  composer.classList.remove('hot', 'typing', 'has-text');
  send.classList.remove('hot');
  $('#chat-empty').classList.add('hide');
  $('#ow-main').classList.add('has-messages');
  $('#ow-chat-new').textContent = 'PCB copper clearance';
  const user = document.createElement('div');
  user.className = 'msg user';
  user.textContent = promptText;
  $('#messages').appendChild(user);
  cursorTo(1640, 640);
  await wait(260);
  if (!alive()) return;
  const asst = document.createElement('div');
  asst.className = 'msg assistant';
  asst.innerHTML = `<img src="${OW_LOGO}" alt="" /><div><div class="msg-head"><strong>${CHAT_MODEL}</strong><small>Today at 14:32</small></div><div class="msg-text"><span class="thinking"><i></i><i></i><i></i></span></div><div class="msg-actions">${ACTIONS}</div></div>`;
  $('#messages').appendChild(asst);
  await wait(560);
  if (!alive()) return;
  const textEl = asst.querySelector('.msg-text');
  textEl.innerHTML = '';
  const answer = document.createElement('span');
  textEl.appendChild(answer);
  const caret = document.createElement('span');
  caret.className = 'caret';
  textEl.appendChild(caret);
  for (const [word, bold] of ANSWER) {
    if (!alive()) return;
    const span = document.createElement('span');
    span.className = 'tok' + (bold ? ' bold' : '');
    span.textContent = word;
    answer.appendChild(span);
    await wait(40);
  }
  if (!alive()) return;
  caret.remove();
  asst.querySelector('.msg-actions').classList.add('show');
  window.demo.chatCompletedAt = performance.now();
}

/* ---------- outro ---------- */
function playOutro() {
  const nodes = $$('#outro-flow .flow-node');
  const links = $$('#outro-flow .flow-link');
  nodes.forEach((n) => n.classList.remove('on'));
  links.forEach((l) => l.classList.remove('on'));
  nodes.forEach((node, i) => {
    later(() => {
      node.classList.add('on');
      if (links[i]) links[i].classList.add('on');
    }, 760 + i * 310);
  });
}

/* ---------- highlights & camera ---------- */
function clearHighlight() {
  for (const el of $$('.hl-box')) {
    el.classList.remove('show');
    setTimeout(() => el.remove(), 380);
  }
}
function highlightRect(x, y, w, h, label = '', opts = {}) {
  clearHighlight();
  const SAFE = { x: 12, y: 84, w: 1896, h: 892 };
  const x0 = Math.max(SAFE.x, x);
  const y0 = Math.max(SAFE.y, y);
  const x1 = Math.min(SAFE.x + SAFE.w, x + w);
  const y1 = Math.min(SAFE.y + SAFE.h, y + h);
  if (x1 - x0 < 12 || y1 - y0 < 12) return;
  const box = document.createElement('div');
  box.className = 'hl-box' + (opts.tone === 'blue' ? ' blue' : '') + (opts.soft ? ' soft' : '');
  box.style.left = x0 + 'px';
  box.style.top = y0 + 'px';
  box.style.width = (x1 - x0) + 'px';
  box.style.height = (y1 - y0) + 'px';
  if (label) {
    let place = opts.place || 'top';
    if (place === 'right' && x1 > SAFE.x + SAFE.w - 420) place = 'top';
    if (place === 'top' && y0 < SAFE.y + 46) place = 'inside';
    if (place === 'bottom' && y1 > SAFE.y + SAFE.h - 46) place = 'inside';
    const tag = document.createElement('div');
    tag.className = 'hl-label' + (place ? ' ' + place : '') + (opts.center ? ' center' : '');
    tag.innerHTML = '<span class="lbl-dot"></span><span>' + label + '</span>';
    box.appendChild(tag);
  }
  $('#stage').appendChild(box);
  requestAnimationFrame(() => requestAnimationFrame(() => box.classList.add('show')));
}
function zoomApp(scale = 1.18, ox = 800, oy = 450) {
  const w = $('#app-window');
  w.style.transformOrigin = `${ox}px ${oy}px`;
  w.style.transform = `scale(${scale})`;
}
function zoomChat(scale = 1.07, ox = null, oy = null) {
  const w = $('.chat-window');
  w.style.transformOrigin = `${ox === null ? 830 : ox}px ${oy === null ? 434 : oy}px`;
  w.style.transform = `scale(${scale})`;
}
function resetZoom() {
  const a = $('#app-window');
  if (a) { a.style.transformOrigin = '800px 450px'; a.style.transform = 'scale(1)'; }
  const c = $('.chat-window');
  if (c) { c.style.transformOrigin = '830px 434px'; c.style.transform = 'scale(1)'; }
}

/* ---------- scenes ---------- */
function hideCursorNow() {
  showCursor(false);
}

function renderCaption(step, title, sub) {
  const total = 9;
  $('#cap-step').textContent = pad2(step);
  $('#cap-title').textContent = title || '';
  $('#cap-sub').textContent = sub || '';
  $('#cap-label').textContent = `STEP ${step} OF ${total}`;
  const dots = $('#cap-dots');
  dots.innerHTML = '';
  for (let i = 1; i <= total; i++) {
    const d = document.createElement('span');
    if (i < step) d.className = 'done';
    if (i === step) d.className = 'now';
    dots.appendChild(d);
  }
  $('#stepcount').textContent = `${pad2(step)} / ${pad2(total)}`;
}

function appFrameUrl(value) {
  const fallback = 'http://127.0.0.1:8787/luntu/';
  if (!value) return fallback;
  try {
    const url = new URL(value, fallback);
    if ((url.protocol === 'http:' || url.protocol === 'https:') &&
        (url.hostname === '127.0.0.1' || url.hostname === 'localhost' || url.hostname === '[::1]')) {
      return url.href;
    }
  } catch (error) {
    // Keep the local fallback for an invalid URL.
  }
  return fallback;
}

function setScene(name, opts = {}) {
  state.explicit = true;
  clearTimers();
  state.scene = name;
  hideCursorNow();
  clearHighlight();
  resetZoom();
  const cinematic = name === 'intro' || name === 'outro' || name === 'stinger';
  document.body.classList.toggle('cinematic', cinematic);
  document.body.dataset.scene = name;
  $$('.scene').forEach((s) => s.classList.remove('active', 'play'));
  const scene = document.getElementById('scene-' + name);
  if (!scene) return;
  scene.classList.add('active');
  void scene.offsetWidth;
  if (cinematic) scene.classList.add('play');
  $('#top-url-text').textContent = opts.url || 'localhost:3002/luntu/';
  if (opts.step) renderCaption(opts.step, opts.title, opts.sub);

  if (name === 'terminal') {
    playTerminal();
  } else if (name === 'app') {
    const frame = $('#app-frame');
    const src = appFrameUrl(opts.appUrl);
    if (opts.reload || !frame.dataset.loaded || frame.getAttribute('src') !== src) {
      frame.dataset.loaded = '1';
      frame.src = src;
    }
  } else if (name === 'chat') {
    resetChat();
    if (opts.autoplay !== false) playChat();
  } else if (name === 'outro') {
    playOutro();
  }
}

window.demo = {
  scene: setScene,
  cursorTo,
  clickAt,
  showCursor,
  hideCursor: hideCursorNow,
  resetChat,
  playChat,
  highlightRect,
  clearHighlight,
  zoomApp,
  zoomChat,
  resetZoom,
  centerOf(sel) {
    const el = typeof sel === 'string' ? $(sel) : sel;
    return center(el);
  }
};

window.addEventListener('load', () => {
  if (state.explicit) return;
  const q = new URLSearchParams(location.search);
  const scene = q.get('scene');
  if (scene) {
    const opts = {};
    if (q.get('step')) {
      opts.step = Number(q.get('step'));
      opts.title = q.get('title') || '';
      opts.sub = q.get('sub') || '';
    }
    if (q.get('url')) opts.url = q.get('url');
    setScene(scene, opts);
  } else {
    setScene('intro');
  }
});
