// Tests for static/js/remote.js: the display page's Remote, the board list and the
// preview's tag kept on what the TV says it's showing.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '../../static/js/remote.js';

const { Remote } = self;

const BOARD = `
  <div class="board board--fluid" id="preview" data-flapboard>
    <div class="engrave"><span>News</span><span data-flapboard-tag>On the display</span></div>
  </div>`;

afterEach(() => {
  document.body.innerHTML = '';
});

describe('remote', () => {
  const NOW = Date.parse('2026-11-30T14:00:00Z');
  const state = (board, seenSecondsAgo, extra = {}) => ({
    sound: true,
    seen_at: seenSecondsAgo === null ? null : new Date(NOW - seenSecondsAgo * 1000).toISOString(),
    view: { board, auto_cycle: false, speed: 2, version: 1 },
    boards: [{ uuid: 'n', name: 'News' }, { uuid: 'g', name: 'GitHub' }],
    ...extra,
  });

  beforeEach(() => {
    document.body.innerHTML = `${BOARD}
      <p data-live-board="News" data-preview="preview"></p>
      <section data-remote data-display-name="Living room">
        <p class="status" data-remote-status></p>
        <button data-show="n" aria-pressed="true">News</button><button data-show="g" aria-pressed="false">GitHub</button>
        <button data-speed="1" aria-pressed="true">Normal</button><button data-speed="2" aria-pressed="false">Fast</button>
        <button class="switch" name="auto_cycle" value="off" aria-checked="true"><span class="switch__state">On</span></button>
        <button class="switch" name="sound" value="on" aria-checked="false"><span class="switch__state">Off</span></button>
      </section>
      <span data-on-display="n"></span><span data-on-display="g" hidden></span>`;
  });

  const pressed = (key) => [...document.querySelectorAll(`[data-${key}]`)].map((b) => b.getAttribute('aria-pressed'));
  const status = () => document.querySelector('[data-remote-status]');

  it('marks what the TV shows on the Remote, the list and the preview', () => {
    Remote.update(state('g', 2), NOW);
    expect(pressed('show')).toEqual(['false', 'true']);
    expect(pressed('speed')).toEqual(['false', 'true']);
    const [cycle, sound] = document.querySelectorAll('.switch');
    expect([cycle.getAttribute('aria-checked'), cycle.value, cycle.textContent]).toEqual(['false', 'on', 'Off']);
    expect([sound.getAttribute('aria-checked'), sound.value, sound.textContent]).toEqual(['true', 'off', 'On']);
    expect([...document.querySelectorAll('[data-on-display]')].map((m) => m.hidden)).toEqual([true, false]);
    expect(document.querySelector('[data-flapboard-tag]').textContent).toBe('Not on the display');
    expect(status().textContent).toBe('Living room is showing GitHub');
    expect(status().classList.contains('status--live')).toBe(true);
  });

  it('says when the TV was last seen, once it has gone quiet', () => {
    Remote.update(state('n', 600), NOW);
    expect(status().textContent).toBe('Living room was last seen 10 minutes ago');
    expect(status().classList.contains('status--live')).toBe(false);
    expect(document.querySelector('[data-flapboard-tag]').textContent).toBe('On the display');
  });

  it('asks for the display link to be opened when no TV has been seen', () => {
    Remote.update(state('n', null), NOW);
    expect(status().textContent).toBe('Open your display link on a screen to see it here');
  });

  it('leaves a draft\'s tag alone', () => {
    document.querySelector('[data-flapboard-tag]').textContent = 'Draft';
    Remote.update(state('g', 2), NOW);
    expect(document.querySelector('[data-flapboard-tag]').textContent).toBe('Draft');
  });

  it('does nothing without a view', () => {
    Remote.update({ boards: [] }, NOW);
    expect(status().textContent).toBe('');
  });
});

describe('ago', () => {
  it('says how long ago in words', () => {
    const { ago } = Remote;
    expect([20e3, 60e3, 300e3, 3600e3, 3 * 3600e3, 86400e3, 3 * 86400e3].map(ago)).toEqual([
      'less than a minute', 'a minute', '5 minutes', 'an hour', '3 hours', 'a day', '3 days',
    ]);
  });
});

describe('display:state', () => {
  it('updates the Remote from each answer board_preview.js gets', () => {
    document.body.innerHTML = '<section data-remote data-display-name="Den"><p data-remote-status></p></section>';
    vi.useFakeTimers();
    vi.setSystemTime(Date.parse('2026-11-30T14:00:00Z'));
    document.dispatchEvent(new CustomEvent('display:state', { detail: {
      seen_at: '2026-11-30T13:59:59Z', view: { board: 'n' }, boards: [{ uuid: 'n', name: 'News' }],
    } }));
    expect(document.querySelector('[data-remote-status]').textContent).toBe('Den is showing News');
    vi.useRealTimers();
  });
});
