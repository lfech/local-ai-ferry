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
const TERM = [
  { kind: 'cmd', text: 'loaf build' },
  { kind: 'out', html: '<span class="term-ico">✓</span><span class="term-out"><strong>built</strong> loaf/luntu + loaf/swift <span class="term-dim">· 26.4 GB</span></span>' },
  { kind: 'cmd', text: 'loaf download models' },
  { kind: 'out', html: '<span class="term-ico">✓</span><span class="term-out"><strong>imported</strong> Qwen3-4B <span class="term-dim">·</span> qwen2.5-0.5b-instruct</span>' },
  { kind: 'cmd', text: 'loaf run all' },
  { kind: 'out', html: '<span class="term-ico">✓</span><span class="term-out"><strong>Luntu</strong> <span class="term-url">http://localhost:3002/luntu/</span></span>', svc: [1] },
  { kind: 'out', html: '<span class="term-ico">✓</span><span class="term-out"><strong>Open WebUI</strong> <span class="term-url">http://localhost:3000</span></span>', svc: [3] },
  { kind: 'out', html: '<span class="term-ico">✓</span><span class="term-out"><strong>Ollama + MS-SWIFT worker</strong> <span class="term-dim">ready · offline</span></span>', svc: [2, 4] }
];

async function playTerminal() {
  clearTimers();
  const run = state.run;
  hideCursorNow();
  const body = $('#term-body');
  body.innerHTML = '';
  const badge = $('#term-badge');
  badge.classList.remove('ready');
  $('#term-badge-text').textContent = 'starting stack…';
  $$('#svc-rows .svc').forEach((el) => { el.classList.remove('on'); el.querySelector('.svc-state').textContent = 'starting'; });

  const alive = () => state.run === run;
  await wait(260);
  if (!alive()) return;

  for (const line of TERM) {
    if (!alive()) return;
    if (line.kind === 'cmd') {
      const row = document.createElement('div');
      row.className = 'term-line cmd';
      row.innerHTML = '<span class="term-prompt">$</span><span class="term-cmd"></span><span class="term-cursor"></span>';
      body.appendChild(row);
      requestAnimationFrame(() => { row.classList.add('show'); });
      const cmdSpan = row.querySelector('.term-cmd');
      const curSpan = row.querySelector('.term-cursor');
      await wait(40);
      for (const ch of line.text) {
        if (!alive()) return;
        cmdSpan.textContent += ch;
        await wait(30);
      }
      await wait(270);
      if (!alive()) return;
      curSpan.remove();
      continue;
    }
    const out = document.createElement('div');
    out.className = 'term-line out';
    out.innerHTML = line.html;
    body.appendChild(out);
    requestAnimationFrame(() => { out.classList.add('show'); });
    if (line.svc) {
      for (const index of line.svc) {
        const svc = $$('#svc-rows .svc')[index - 1];
        if (svc) {
          svc.classList.add('on');
          svc.querySelector('.svc-state').textContent = index === 4 ? 'ready' : 'running';
        }
      }
    }
    if (line.svc && line.svc.includes(4)) {
      badge.classList.add('ready');
      $('#term-badge-text').textContent = 'stack ready · offline';
    }
    await wait(360);
  }
  if (!alive()) return;
  const prompt = document.createElement('div');
  prompt.className = 'term-line cmd';
  prompt.innerHTML = '<span class="term-prompt">$</span><span class="term-cmd"></span><span class="term-cursor"></span>';
  body.appendChild(prompt);
  await wait(40);
  if (alive()) prompt.classList.add('show');
}

/* ---------- chat ---------- */
const PROMPT = 'What copper clearance should I use for a 3.3 V signal on a standard 4-layer board?';
const ANSWER = [
  ['For '], ['a '], ['standard '], ['4-layer '], ['board '], ['with '], ['1 '], ['oz '], ['copper, '], ['keep '], ['at '], ['least '],
  ['6 mil (0.15 mm)', true], [' clearance '], ['between '], ['a '], ['3.3 V '], ['signal '], ['trace '], ['and '], ['adjacent '], ['copper. ', false],
  ['Use '], ['8–10 mil', true], [' near '], ['board '], ['edges '], ['or '], ['with '], ['higher '], ['voltage. ', false],
  ['A '], ['continuous '], ['ground '], ['plane '], ['on '], ['layer 2 '], ['keeps '], ['the '], ['return '], ['path '], ['short.', false]
];

function center(el) {
  const r = el.getBoundingClientRect();
  return [r.left + r.width / 2, r.top + r.height / 2];
}

function resetChat() {
  clearTimers();
  const msgs = $('#messages');
  msgs.innerHTML = '';
  $('#chat-empty').classList.remove('hide');
  const composer = $('#chat-composer');
  composer.classList.remove('hot', 'typing', 'has-text');
  $('#composer-text').textContent = '';
  const picker = $('#model-picker');
  picker.classList.remove('hot');
  $('#model-menu').classList.remove('open');
  $$('.mm-option').forEach((o) => o.classList.remove('hot'));
  $('#model-current').textContent = 'granite-4.0-h-350m:latest';
  const send = $('#send-btn');
  send.classList.remove('hot');
  const status = $('#chat-status');
  status.classList.remove('done');
  status.textContent = 'Model ready · served locally by Ollama';
}

async function playChat() {
  resetChat();
  const run = state.run;
  const alive = () => state.run === run;
  const picker = $('#model-picker');
  const menu = $('#model-menu');
  const option = $('.mm-option[data-model="pcb-assistant:latest"]');
  const composer = $('#chat-composer');
  const composerText = $('#composer-text');
  const send = $('#send-btn');

  cursorTo(center(picker)[0], center(picker)[1], true);
  await wait(280);
  if (!alive()) return;
  const pp = center(picker);
  clickAt(pp[0], pp[1]);
  picker.classList.add('hot');
  menu.classList.add('open');
  await wait(460);
  if (!alive()) return;
  const op = center(option);
  cursorTo(op[0], op[1]);
  await wait(480);
  if (!alive()) return;
  clickAt(op[0], op[1]);
  option.classList.add('hot');
  $('#model-current').textContent = 'pcb-assistant:latest';
  await wait(220);
  if (!alive()) return;
  menu.classList.remove('open');
  picker.classList.remove('hot');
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
    await wait(11);
  }
  await wait(180);
  if (!alive()) return;
  const sp = center(send);
  cursorTo(sp[0], sp[1]);
  await wait(260);
  if (!alive()) return;
  clickAt(sp[0], sp[1]);
  send.classList.add('hot');
  composer.classList.remove('hot', 'typing');
  const promptText = composerText.textContent;
  composerText.textContent = '';
  composer.classList.remove('has-text');
  await wait(220);
  if (!alive()) return;
  send.classList.remove('hot');
  // user message
  $('#chat-empty').classList.add('hide');
  const user = document.createElement('div');
  user.className = 'msg user';
  user.textContent = promptText;
  $('#messages').appendChild(user);
  cursorTo(1460, 760);
  await wait(280);
  if (!alive()) return;
  // assistant message with thinking dots
  const asst = document.createElement('div');
  asst.className = 'msg assistant';
  asst.innerHTML = '<div class="msg-head"><div class="avatar">P</div><strong>pcb-assistant</strong><span class="mini-pill accent">pcb-assistant:latest</span></div><div class="msg-text"><span class="thinking"><i></i><i></i><i></i></span></div>';
  $('#messages').appendChild(asst);
  await wait(620);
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
    await wait(42);
  }
  if (!alive()) return;
  caret.remove();
  const meta = document.createElement('div');
  meta.className = 'msg-meta';
  meta.innerHTML = '<span class="cdot green"></span><span>Grounded in pcb-qa · best checkpoint (step 120) · Q4_K_M</span>';
  textEl.appendChild(meta);
  const status = $('#chat-status');
  status.classList.add('done');
  status.textContent = 'Answer complete · served locally by Ollama · pcb-assistant:latest';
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
    const src = opts.appUrl || 'http://127.0.0.1:8787/luntu/';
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
    if (q.get('appUrl')) opts.appUrl = q.get('appUrl');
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
