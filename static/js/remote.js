/*
 * static/js/remote.js — the display page's Remote (boards/_remote.html), kept true.
 *
 * board_preview.js polls the display's state and sends each answer as a
 * display:state event. This marks what the TV says it's showing, and how, on
 * the Remote, the board list and the preview's tag, and says whether the TV
 * is on. The Remote works only online, so this isn't precached.
 */
(function () {
  'use strict';

  const SAVED = 'On the display';
  const NOT_SHOWN = 'Not on the display';
  const DRAFT = 'Draft';
  // How long after the TV's last poll it still counts as on (views.SEEN_RECENTLY_SECONDS).
  const SEEN_RECENTLY_MS = 15000;

  // "3 minutes", "an hour": how long ago, in words, from a number of milliseconds.
  function ago(ms) {
    const minutes = Math.round(ms / 60000);
    if (minutes < 1) return 'less than a minute';
    if (minutes < 60) return minutes === 1 ? 'a minute' : minutes + ' minutes';
    const hours = Math.round(minutes / 60);
    if (hours < 24) return hours === 1 ? 'an hour' : hours + ' hours';
    const days = Math.round(hours / 24);
    return days === 1 ? 'a day' : days + ' days';
  }

  // Mark the chosen option of a segmented control.
  function press(buttons, key, value) {
    buttons.forEach(function (button) {
      button.setAttribute('aria-pressed', String(button.dataset[key] === String(value)));
    });
  }

  // Show what the TV is showing, and how, on the Remote, the board list and the preview.
  function update(state, now) {
    const view = state.view;
    if (!view) return;
    const shown = state.boards.find(function (b) { return b.uuid === view.board; });
    const card = document.querySelector('[data-remote]');
    if (card) {
      press(card.querySelectorAll('[data-show]'), 'show', view.board);
      press(card.querySelectorAll('[data-speed]'), 'speed', view.speed);
      [['auto_cycle', view.auto_cycle], ['sound', state.sound]].forEach(function (pair) {
        const toggle = card.querySelector('.switch[name="' + pair[0] + '"]');
        if (!toggle) return;
        toggle.setAttribute('aria-checked', String(Boolean(pair[1])));
        toggle.value = pair[1] ? 'off' : 'on';
        toggle.querySelector('.switch__state').textContent = pair[1] ? 'On' : 'Off';
      });
      const status = card.querySelector('[data-remote-status]');
      const seen = state.seen_at ? now - new Date(state.seen_at).getTime() : null;
      const live = seen !== null && seen < SEEN_RECENTLY_MS;
      const name = card.dataset.displayName;
      status.classList.toggle('status--live', live);
      status.textContent = live ? name + ' is showing ' + (shown ? shown.name : '')
        : seen !== null ? name + ' was last seen ' + ago(seen) + ' ago'
        : 'Open your display link on a screen to see it here';
    }
    document.querySelectorAll('[data-on-display]').forEach(function (mark) {
      mark.hidden = mark.dataset.onDisplay !== view.board;
    });
    document.querySelectorAll('[data-live-board]').forEach(function (line) {
      const board = document.getElementById(line.dataset.preview);
      const notShown = !shown || shown.name !== line.dataset.liveBoard;
      if (board.dataset.notShown === String(notShown)) return;
      board.dataset.notShown = String(notShown);
      const tag = board.querySelector('[data-flapboard-tag]');
      if (tag.textContent !== DRAFT) tag.textContent = notShown ? NOT_SHOWN : SAVED;
    });
  }

  document.addEventListener('display:state', function (event) { update(event.detail, Date.now()); });

  self.Remote = { update: update, ago: ago };
})();
