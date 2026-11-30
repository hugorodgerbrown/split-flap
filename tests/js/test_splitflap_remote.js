// Tests for static/js/splitflap.js and the display page's Remote: the TV follows a
// change made elsewhere (state.view), reports its own back to data-view-url, and
// reloads when the Remote's Reload is pressed.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '../../static/js/flaptext.js';
import '../../static/js/flapmotion.js';

const page = (attrs = '') => `
  <div class="stage">
    <div class="board" id="board" data-state-url="/d/x/state.json" data-poll-seconds="1" data-sound="off" data-replays="0" data-reloads="0" ${attrs}>
      <div class="grid" id="grid"></div>
      <div class="engrave"><span id="boardName"></span><span id="boardPage"></span><span id="leds"></span></div>
    </div>
  </div>
  <p id="soundHint" hidden>Tap for sound</p>
  <div id="hud">
    <div id="tabs"></div><div id="speed"></div>
    <button id="cycle" type="button" aria-pressed="true">Auto-cycle</button>
    <button id="sound" type="button" aria-pressed="false">Sound</button>
    <button id="replay" type="button">Replay</button>
    <button id="fs" type="button">Full screen</button>
  </div>`;

const BOARDS = [
  { uuid: 'a', name: 'Weather', message: '', posted_at: null },
  { uuid: 'b', name: 'GitHub', message: '', posted_at: null },
  { uuid: 'c', name: 'News', message: '', posted_at: null },
];

let state;
let reports;
let version;

async function load(attrs = 'data-view-url="/d/x/view.json" data-speed="1"', { polled = true } = {}) {
  version = 3;
  state = {
    sound: false, sound_delay_ms: 0, replays: 0, reloads: 0, boards: BOARDS,
    view: { board: 'a', auto_cycle: true, speed: 1, version },
  };
  reports = [];
  document.body.innerHTML = page(attrs);
  vi.useFakeTimers();
  vi.stubGlobal('matchMedia', () => ({ matches: true }));
  vi.stubGlobal('fetch', vi.fn(async (url, options = {}) => {
    if (options.method === 'POST') {
      const report = JSON.parse(options.body);
      reports.push(report);
      version += 1;
      // The server keeps what the TV reports, as views.tv_view does.
      const board = report.board ?? state.view.board;
      state = { ...state, view: { ...state.view, ...report, board, version } };
      return { ok: true, json: async () => ({ version }) };
    }
    // An ETag that moves with the state, and a 304 while it's the one sent, as views.tv_state does.
    const tag = JSON.stringify(state);
    if (options.headers?.['If-None-Match'] === tag) return { status: 304 };
    return { status: 200, headers: { get: () => tag }, json: async () => state };
  }));
  vi.resetModules();
  await import('../../static/js/splitflap.js');
  if (polled) await poll();
}

async function poll() {
  await vi.advanceTimersByTimeAsync(1000);
}

const showing = () => document.getElementById('boardName').textContent;
const press = (key) => window.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
const speeds = () => [...document.querySelectorAll('#speed button')].map(b => b.getAttribute('aria-pressed'));

// Each test loads the script again; take the last one's window listeners away so
// only this test's TV hears its key presses.
let listeners;
const add = window.addEventListener.bind(window);

beforeEach(() => {
  listeners = [];
  window.addEventListener = (...args) => { listeners.push(args); add(...args); };
  vi.stubGlobal('location', { reload: vi.fn() });
});

afterEach(() => {
  listeners.forEach(args => window.removeEventListener(...args));
  window.addEventListener = add;
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('a change made elsewhere', () => {
  it('turns the TV to the board the Remote chose, and sets its cycle and speed', async () => {
    await load();
    expect(showing()).toBe('Weather');
    state = { ...state, view: { board: 'b', auto_cycle: false, speed: 2, version: 4 } };
    await poll();
    expect(showing()).toBe('GitHub');
    expect(document.getElementById('cycle').getAttribute('aria-pressed')).toBe('false');
    expect(speeds()).toEqual(['false', 'false', 'true']);
    expect(reports).toEqual([]);  // following isn't reported back
  });

  it('ignores a view it has already followed', async () => {
    await load();
    press('ArrowRight');
    await poll();
    expect(showing()).toBe('GitHub');
    // An answer from before the report landed still says Weather, at an older version.
    state = { ...state, view: { board: 'a', auto_cycle: true, speed: 1, version: 3 } };
    await poll();
    expect(showing()).toBe('GitHub');
  });

  it('follows a change that landed while its own report was on its way', async () => {
    await load();
    let land;
    fetch.mockImplementationOnce(async (url, options) => {
      reports.push(JSON.parse(options.body));
      await new Promise((resolve) => { land = resolve; });
      return { ok: true, json: async () => ({ version: 4 }) };
    });
    press('+');
    await vi.advanceTimersByTimeAsync(300);  // the report is sent, and waits
    // Meanwhile the Remote turns the TV to GitHub, after the report.
    state = { ...state, view: { board: 'b', auto_cycle: true, speed: 2, version: 5 } };
    await poll();
    expect(showing()).toBe('Weather');  // held back while the report is out
    land();
    await poll();
    expect(showing()).toBe('GitHub');
    expect(fetch.mock.calls.at(-1)[1].headers).toEqual({});  // asked afresh, not with the old ETag
  });

  it('gives a new post on the board already showing a full turn', async () => {
    await load();
    await vi.advanceTimersByTimeAsync(25000);
    const boards = BOARDS.map((b) => (b.uuid === 'a' ? { ...b, message: 'NEW', posted_at: '2026-11-30T14:00:00Z' } : b));
    state = { ...state, boards, view: { ...state.view, version: 4 } };
    await poll();
    await vi.advanceTimersByTimeAsync(20000);  // past where the old turn would have ended
    expect(showing()).toBe('Weather');
    await vi.advanceTimersByTimeAsync(12000);
    expect(showing()).toBe('GitHub');
  });

  it('starts at the display\'s speed, as the page was drawn', async () => {
    await load('data-view-url="/d/x/view.json" data-speed="0"', { polled: false });
    expect(speeds()).toEqual(['true', 'false', 'false']);
  });
});

describe('a change made here', () => {
  it('reports the TV remote\'s board, as one report for a held arrow key', async () => {
    await load();
    press('ArrowRight');
    press('ArrowRight');
    await poll();
    expect(showing()).toBe('News');
    expect(reports).toEqual([{ board: 'c' }]);
    await poll();
    expect(showing()).toBe('News');
  });

  it('reports auto-cycle, speed and sound', async () => {
    await load();
    press(' ');
    press('+');
    document.getElementById('sound').click();
    await poll();
    expect(reports).toEqual([{ auto_cycle: false, speed: 2, sound: true }]);
  });

  it('reports each turn of auto-cycle, so the Remote follows it', async () => {
    await load();
    await vi.advanceTimersByTimeAsync(31000);
    expect(showing()).toBe('GitHub');
    expect(reports).toContainEqual({ board: 'b' });
  });

  it('reports nothing from a page drawn without a report address', async () => {
    await load('');
    press('ArrowRight');
    await poll();
    expect(showing()).toBe('GitHub');
    expect(reports).toEqual([]);
  });

  it('keeps its change when the report can\'t be sent', async () => {
    await load();
    fetch.mockImplementationOnce(async () => { throw new Error('offline'); });
    press('ArrowRight');
    await vi.advanceTimersByTimeAsync(300);
    expect(showing()).toBe('GitHub');
  });
});

describe('reload', () => {
  it('reloads the page when the Remote\'s Reload is pressed', async () => {
    await load();
    expect(location.reload).not.toHaveBeenCalled();
    state = { ...state, reloads: 1 };
    await poll();
    expect(location.reload).toHaveBeenCalledTimes(1);
  });
});
