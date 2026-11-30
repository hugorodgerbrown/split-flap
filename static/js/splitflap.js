/*
 * static/js/splitflap.js — the split-flap board the TV shows (/d/<uuid>/).
 *
 * Draws a 22x6 grid of flap modules that turn through a fixed drum of
 * characters, colour tiles and pictograms to reach each new message. It
 * polls the display's state (data-state-url) and flips only the tiles that
 * change. Boards show only what they're given: an empty board shows its name.
 *
 * The flap sound follows the display page's setting (state.sound) whenever it
 * changes; the HUD's Sound button and the S key switch it for this screen
 * meanwhile. Browsers start sound only after a tap or key press, so until then
 * a sound that's on shows "Tap for sound".
 *
 * A clack is heard a little after it's played (the browser's audio buffer, then
 * any soundbar), and a flap lasts about 50 ms, so while the sound plays each flap
 * is drawn that much later than its clack is played: the delay the browser
 * reports plus the display's Sound timing (state.sound_delay_ms). The display
 * page's Replay button (state.replays) flips the board again from blank, as do
 * the HUD's Replay button and the R key, so the sound can be checked on this screen.
 *
 * Which board shows, auto-cycle and flip speed are the display's (state.view),
 * set from the display page's Remote or Claude. This screen follows each change
 * (state.view.version moves on), and reports its own (its remote, its keys,
 * auto-cycle turning) to data-view-url, so the Remote shows what's really here.
 * The Remote's Reload (state.reloads) reloads this page.
 */
(() => {
  const { COLS, ROWS, message } = self.FlapText;
  const { Board } = self.FlapMotion;
  const CYCLE_MS = 30000;
  // Flip speed presets: each multiplies flap timing and the cascade delay.
  const SPEEDS = [{ name: 'Slow', k: 1.8 }, { name: 'Normal', k: 1 }, { name: 'Fast', k: 0.5 }];

  // ---- Boards: whatever the server says each one shows, filled by poll() ----
  const root = document.getElementById('board');
  // The display's speed, as the page was drawn; the server keeps it.
  let speed = SPEEDS[+root.dataset.speed] ? +root.dataset.speed : 1;
  let BOARDS = [];

  // A posted message, or the board's name while it has none, laid out as the
  // board says (a GitHub board's list starts top-left).
  const renderBoard = b => message(b ? (b.message || b.name) : '', b?.align);

  // ---- Flap cells (static/js/flapmotion.js) ----
  const board = new Board(document.getElementById('grid'), {
    clack: () => sound.clack(),
    lagMs: () => sound.lagMs(),
    speed: () => SPEEDS[speed].k,
  });
  const show = lines => board.show(lines);
  // Draw the active board, and the page of its list (a GitHub board's "1 / 3") on the bezel.
  const pageEl = document.getElementById('boardPage');
  function draw() {
    pageEl.textContent = BOARDS[active]?.page || '';
    show(renderBoard(BOARDS[active]));
  }
  // Flip every tile again from blank, as if the message had just arrived.
  function replay() {
    board.snap([]);
    draw();
  }

  // ---- Sound: a short synthesised clack per flap, throttled into a rattle ----
  const sound = {
    on: false, ctx: null, bufs: [], last: 0,
    // The display's Sound timing: extra delay, in ms, for what the browser can't see (a soundbar).
    delayMs: 0,
    // Whether the browser is playing: it holds sound back until a tap or key press.
    running() { return this.ctx?.state === 'running'; },
    // How long after its clack is played to draw a flap: none while nothing plays.
    lagMs() {
      if (!this.on || !this.running()) return 0;
      const reported = ((this.ctx.outputLatency || 0) + (this.ctx.baseLatency || 0)) * 1000;
      return Math.round(reported + this.delayMs);
    },
    init() {
      if (this.ctx) return;
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      this.ctx = new Ctx();
      const sr = this.ctx.sampleRate;
      for (let v = 0; v < 4; v++) {
        const n = Math.floor(sr * 0.03);
        const buf = this.ctx.createBuffer(1, n, sr);
        const data = buf.getChannelData(0);
        const tone = 1500 + v * 260;
        for (let i = 0; i < n; i++) {
          const t = i / sr;
          data[i] = (Math.random() * 2 - 1) * Math.exp(-t * 380) * 0.7
            + Math.sin(2 * Math.PI * tone * t) * Math.exp(-t * 700) * 0.35
            + Math.sin(2 * Math.PI * 180 * t) * Math.exp(-t * 120) * 0.3;
        }
        this.bufs.push(buf);
      }
      this.out = this.ctx.createGain();
      this.out.gain.value = 0.5;
      const lp = this.ctx.createBiquadFilter();
      lp.type = 'lowpass'; lp.frequency.value = 6000;
      this.out.connect(lp).connect(this.ctx.destination);
    },
    clack() {
      if (!this.on || !this.ctx) return;
      const t = this.ctx.currentTime;
      if (t - this.last < 0.005) return;
      this.last = t;
      const src = this.ctx.createBufferSource();
      src.buffer = this.bufs[(Math.random() * this.bufs.length) | 0];
      src.playbackRate.value = 0.85 + Math.random() * 0.3;
      const g = this.ctx.createGain();
      g.gain.value = 0.08 + Math.random() * 0.08;
      src.connect(g).connect(this.out);
      src.start();
    },
  };

  // ---- Sizing: fit the board to the screen ----
  function fit() {
    const stage = document.querySelector('.stage');
    const cs = getComputedStyle(stage);
    const availW = stage.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const availH = stage.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    const R = { ch: 1.38, gx: 0.12, gy: 0.16, pad: 0.85 };
    const unitsW = COLS + (COLS - 1) * R.gx + 2 * R.pad;
    const unitsH = ROWS * R.ch + (ROWS - 1) * R.gy + R.pad * 2.6;
    const cw = Math.max(8, Math.min(availW / unitsW, (availH * 0.94) / unitsH));
    const s = document.documentElement.style;
    s.setProperty('--cw', cw + 'px');
    s.setProperty('--ch', cw * R.ch + 'px');
    s.setProperty('--gx', cw * R.gx + 'px');
    s.setProperty('--gy', cw * R.gy + 'px');
    s.setProperty('--pad', cw * R.pad + 'px');
    s.setProperty('--fs', cw * R.ch * 0.66 + 'px');
    s.setProperty('--r', Math.max(1, cw * 0.07) + 'px');
  }
  addEventListener('resize', fit);
  fit();

  // ---- Board switching ----
  const tabs = document.getElementById('tabs');
  const leds = document.getElementById('leds');
  const nameEl = document.getElementById('boardName');
  let active = 0, auto = true, lastSwitch = Date.now();
  let shownPost = null;  // the posted_at of the board on screen when it was turned to

  // Rebuild the tabs and lights when the boards (or their names or order) change.
  function setBoards(boards) {
    const names = boards.map(b => b.name).join('\n');
    const changed = names !== BOARDS.map(b => b.name).join('\n');
    BOARDS = boards;
    if (!changed) return;
    tabs.replaceChildren();
    leds.replaceChildren();
    BOARDS.forEach((b, i) => {
      const btn = document.createElement('button');
      btn.type = 'button'; btn.role = 'tab'; btn.textContent = b.name;
      btn.addEventListener('click', () => pick(i));
      tabs.appendChild(btn);
      const led = document.createElement('span');
      led.className = 'led';
      leds.appendChild(led);
    });
    select(Math.min(active, BOARDS.length - 1));
  }

  function select(i) {
    if (!BOARDS.length) return;
    active = (i + BOARDS.length) % BOARDS.length;
    lastSwitch = Date.now();
    shownPost = BOARDS[active].posted_at;
    [...tabs.children].forEach((t, j) => t.setAttribute('aria-selected', j === active));
    [...leds.children].forEach((l, j) => l.classList.toggle('on', j === active));
    nameEl.textContent = BOARDS[active].name;
    draw();
  }

  // Turn to a board here, and tell the server so the display page knows.
  function pick(i) {
    select(i);
    if (BOARDS.length) report({ board: BOARDS[active].uuid });
  }

  setInterval(() => {
    if (auto && Date.now() - lastSwitch > CYCLE_MS) pick(active + 1);
    else draw();
  }, 1000);

  // ---- Controls ----
  const hud = document.getElementById('hud');
  const cycleBtn = document.getElementById('cycle');
  const soundBtn = document.getElementById('sound');
  const soundHint = document.getElementById('soundHint');

  function setAuto(v) { auto = v; lastSwitch = Date.now(); cycleBtn.setAttribute('aria-pressed', v); }
  function toggleAuto() { setAuto(!auto); report({ auto_cycle: auto }); }
  const canPlay = Boolean(window.AudioContext || window.webkitAudioContext);
  function showSound() {
    soundBtn.setAttribute('aria-pressed', sound.on);
    soundHint.hidden = !sound.on || sound.running() || !canPlay;
  }
  // Try to start the sound; most browsers let it start only from a tap or key press.
  function startSound() {
    if (!sound.on || sound.running()) return;
    // Safari's default session is muted by silent mode; a video's isn't.
    if (navigator.audioSession) navigator.audioSession.type = 'playback';
    sound.init();
    if (!sound.ctx) return;
    sound.ctx.onstatechange = showSound;
    sound.ctx.resume?.().catch(() => {});
  }
  function setSound(on) {
    sound.on = on;
    showSound();
    startSound();
  }
  function toggleSound() {
    // A press while the sound waits for one starts it, rather than turning it off.
    if (sound.on && !sound.running()) startSound();
    else {
      setSound(!sound.on);
      // Reported, it's the display's setting now; otherwise it's this screen's until that changes.
      if (report({ sound: sound.on })) soundSetting = sound.on;
    }
  }
  function toggleFs() {
    try {
      if (document.fullscreenElement) document.exitFullscreen();
      else document.documentElement.requestFullscreen?.().catch(() => {});
    } catch (e) {}
  }

  const speedGroup = document.getElementById('speed');
  SPEEDS.forEach((sp, i) => {
    const btn = document.createElement('button');
    btn.type = 'button'; btn.textContent = sp.name;
    btn.addEventListener('click', () => changeSpeed(i));
    speedGroup.appendChild(btn);
  });
  function setSpeed(i) {
    speed = Math.max(0, Math.min(SPEEDS.length - 1, i));
    [...speedGroup.children].forEach((b, j) => {
      b.setAttribute('aria-pressed', j === speed);
    });
  }
  function changeSpeed(i) { setSpeed(i); report({ speed: speed }); }
  setSpeed(speed);

  cycleBtn.addEventListener('click', toggleAuto);
  soundBtn.addEventListener('click', toggleSound);
  document.getElementById('replay').addEventListener('click', replay);
  document.getElementById('fs').addEventListener('click', toggleFs);

  // Any tap or key press starts a sound that's waiting, except the Sound button and S,
  // which do it themselves. A touch counts as a tap only once the finger lifts
  // (pointerup), so Safari on an iPad ignores pointerdown.
  const soundKey = e => e.target.closest?.('#sound') || (e.type === 'keydown' && e.key.toLowerCase() === 's');
  ['pointerdown', 'pointerup', 'keydown'].forEach(ev => addEventListener(ev, e => { if (!soundKey(e)) startSound(); }, { capture: true }));

  addEventListener('keydown', e => {
    poke();
    if (e.target.closest?.('button') && (e.key === 'Enter' || e.key === ' ')) return;
    const k = e.key.toLowerCase();
    if (k === 'arrowright') pick(active + 1);
    else if (k === 'arrowleft') pick(active - 1);
    else if (/^[1-9]$/.test(k) && +k <= BOARDS.length) pick(+k - 1);
    else if (k === ' ') { e.preventDefault(); toggleAuto(); }
    else if (k === 's') toggleSound();
    else if (k === 'r') replay();
    else if (k === '-' || k === '_') changeSpeed(speed - 1);
    else if (k === '=' || k === '+') changeSpeed(speed + 1);
    else if (k === 'f') toggleFs();
  });

  // Hide the controls and cursor when nobody is touching anything.
  let idleTimer;
  function poke() {
    document.body.classList.remove('idle');
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => document.body.classList.add('idle'), 3500);
  }
  ['mousemove', 'pointerdown', 'touchstart'].forEach(ev => addEventListener(ev, poke, { passive: true }));
  poke();

  // Keep the TV awake while the board is showing.
  let lock = null;
  async function wake() {
    try { if (!lock && navigator.wakeLock) { lock = await navigator.wakeLock.request('screen'); lock.addEventListener('release', () => { lock = null; }); } } catch (e) {}
  }
  addEventListener('pointerdown', wake, { once: true });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) wake(); });
  // iOS stops the sound when the screen locks or another app plays; on coming back,
  // try again, and if it won't start ask for a tap.
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return;
    startSound();
    showSound();
  });

  // ---- Reports: tell the server what this screen did, so the Remote shows it ----
  // The view's version this screen is on; -1 until the first answer, which it follows.
  let viewVersion = -1;
  let pending = null;   // changes waiting to be sent
  let sending = false;  // a report is on its way
  let reportTimer = null;
  // Collect changes for a moment (a held arrow key is one report), then send them.
  // Returns whether this screen reports at all (a page drawn without data-view-url doesn't).
  function report(fields) {
    if (!root.dataset.viewUrl) return false;
    pending = Object.assign(pending || {}, fields);
    clearTimeout(reportTimer);
    reportTimer = setTimeout(sendReport, 250);
    return true;
  }
  async function sendReport() {
    if (sending || !pending) return;
    const body = JSON.stringify(pending);
    pending = null;
    sending = true;
    try {
      const response = await fetch(root.dataset.viewUrl, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body,
      });
      if (response.ok) viewVersion = Math.max(viewVersion, (await response.json()).version);
    } catch (e) {
      // Offline: this screen keeps its change; the Remote catches up when it next reports.
    }
    sending = false;
    if (pending) sendReport();
  }
  // Follow a change made elsewhere: the Remote, Claude, another screen, or a new post.
  function follow(view) {
    const i = BOARDS.findIndex(b => b.uuid === view.board);
    // Turn to it, or, for a new post on the board already showing, give it a full turn.
    if (i >= 0 && (i !== active || BOARDS[i].posted_at !== shownPost)) select(i);
    if (Boolean(view.auto_cycle) !== auto) setAuto(Boolean(view.auto_cycle));
    if (SPEEDS[view.speed] && view.speed !== speed) setSpeed(view.speed);
    viewVersion = view.version;
  }

  // ---- Live content: ask the server what each board shows ----
  let etag = null;
  // The display page's sound setting, as last seen. The page carries it, so a tap
  // before the first poll still starts the sound.
  let soundSetting = root.dataset.sound === 'on';
  setSound(soundSetting);
  sound.delayMs = +root.dataset.soundDelay || 0;
  let replays = root.dataset.replays ?? null;
  const reloads = root.dataset.reloads ?? null;
  async function poll() {
    try {
      const response = await fetch(root.dataset.stateUrl, {
        headers: etag ? { 'If-None-Match': etag } : {},
        cache: 'no-cache',
      });
      if (response.status === 200) {
        etag = response.headers.get('ETag');
        const state = await response.json();
        setBoards(state.boards);
        if (!pending && !sending && Boolean(state.sound) !== soundSetting) {
          soundSetting = Boolean(state.sound);
          setSound(soundSetting);
        }
        sound.delayMs = +state.sound_delay_ms || 0;
        // Reload pressed on the display page since the page was drawn.
        if (reloads !== null && state.reloads !== undefined && String(state.reloads) !== reloads) {
          location.reload();
          return;
        }
        // Changed elsewhere, and not by a report of ours still on its way. While one is,
        // forget the ETag, so this answer comes again once the report lands.
        if (pending || sending) etag = null;
        else if (state.view && state.view.version > viewVersion) follow(state.view);
        // Replay pressed on the display page since the page was drawn.
        const replayed = replays !== null && String(state.replays) !== replays;
        replays = String(state.replays);
        if (replayed) replay();
        else draw();
      }
    } catch (e) {
      // Offline, or the server is restarting: keep showing what we have.
    }
    setTimeout(poll, (+root.dataset.pollSeconds || 5) * 1000);
  }

  const start = () => setTimeout(poll, 400);
  (document.fonts?.ready || Promise.resolve()).then(start, start);
})();
