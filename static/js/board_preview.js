/*
 * static/js/board_preview.js — the display page's preview, kept up to date.
 *
 * The server draws the board (boards/_flapboard.html). With this file the
 * preview follows the editor ("Draft", row counts, Save only for a change
 * that fits), palette keys type their code, and a Routine's post appears
 * live. board_motion.js makes it flip. Each answer goes out as a display:state
 * event, for remote.js.
 */
(function () {
  'use strict';

  const SVG = 'http://www.w3.org/2000/svg';
  const DRAFT = 'Draft';
  const SAVED = 'On the display';

  function face(symbol, pictograms) {
    const el = document.createElement('span');
    el.className = 'face';
    if (symbol[0] === '{') {
      el.className = 'face colour t-' + symbol[1];
    } else if (symbol.length > 1) {
      const svg = document.createElementNS(SVG, 'svg');
      svg.setAttribute('class', 'face__icon');
      svg.setAttribute('aria-hidden', 'true');
      const use = document.createElementNS(SVG, 'use');
      use.setAttribute('href', pictograms + '#' + symbol.slice(1, -1));
      svg.appendChild(use);
      el.appendChild(svg);
    } else {
      el.textContent = symbol.trim();
    }
    return el;
  }

  // One still flap module, as board.css draws it: two halves showing one face.
  function cell(symbol, pictograms) {
    const el = document.createElement('div');
    el.className = 'cell';
    ['half top', 'half bottom'].forEach(function (cls) {
      const half = document.createElement('div');
      half.className = cls;
      half.appendChild(face(symbol, pictograms));
      el.appendChild(half);
    });
    return el;
  }

  // Draw ``text`` on a board, as the display would show it.
  function draw(board, name, text) {
    const { COLS, parse, message } = self.FlapText;
    board.dataset.text = text;
    board.setAttribute('aria-label', name + ': ' + text);
    if (board.motion) return board.motion.snap(message(text, board.dataset.align));
    const tiles = [];
    message(text, board.dataset.align).forEach(function (line) {
      const symbols = parse(line).slice(0, COLS);
      while (symbols.length < COLS) symbols.push(' ');
      symbols.forEach(function (symbol) {
        tiles.push(cell(symbol, board.dataset.pictograms));
      });
    });
    board.querySelector('[data-flapboard-grid]').replaceChildren(...tiles);
  }

  // How many rows a message fills, and whether that's more than the board has.
  function measure(text) {
    const { ROWS, wrap } = self.FlapText;
    const rows = text.trim() ? wrap(text.trim()).length : 0;
    return { rows: rows, fits: rows <= ROWS };
  }

  function insert(textarea, code) {
    const start = textarea.selectionStart ?? textarea.value.length;
    const end = textarea.selectionEnd ?? start;
    textarea.setRangeText(code, start, end, 'end');
    textarea.focus();
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function editor(form) {
    const board = document.getElementById(form.dataset.preview);
    const textarea = form.querySelector('textarea');
    const save = form.querySelector('[data-save]');
    const rowCount = form.querySelector('[data-row-count]');
    const charCount = form.querySelector('[data-char-count]');
    const tag = board.querySelector('[data-flapboard-tag]');
    const { ROWS } = self.FlapText;

    function update() {
      const text = textarea.value;
      const { rows, fits } = measure(text);
      const draft = text.trim() !== form.dataset.saved.trim();
      draw(board, form.dataset.name, text.trim() || form.dataset.name);
      tag.textContent = draft ? DRAFT : board.dataset.notShown === 'true' ? 'Not on the display' : SAVED;
      rowCount.textContent = fits
        ? rows + ' of ' + ROWS + ' rows'
        : rows + ' of ' + ROWS + ' rows: shorten it so nothing is cut off';
      rowCount.classList.toggle('editor__count--over', !fits);
      charCount.textContent = text.length + ' / ' + form.dataset.maxLength;
      save.disabled = !draft || !fits;
    }

    textarea.addEventListener('input', update);
    form.querySelectorAll('[data-palette]').forEach(function (palette) {
      palette.hidden = false;
      palette.addEventListener('click', function (event) {
        const key = event.target.closest('[data-insert]');
        if (key) insert(textarea, key.dataset.insert);
      });
    });
    update();
    return update;
  }

  const WHEN = { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' };

  function posted(line, at) {
    if (!at) {
      line.textContent = 'Nothing posted yet, so the display shows its name.';
      return;
    }
    const time = document.createElement('time');
    time.dateTime = at;
    time.textContent = new Date(at).toLocaleString('en-GB', WHEN);
    line.replaceChildren('Posted ', time);
  }

  // Keep the preview on what the server says the board shows.
  function live(status) {
    const board = document.getElementById(status.dataset.preview);
    const name = status.dataset.liveBoard;
    let etag = null;
    let shown = status.dataset.postedAt || null;  // posted_at as the server drew it
    const form = document.querySelector('form[data-board-editor][data-preview="' + status.dataset.preview + '"]');

    // Show a new post, in the editor too unless it holds a draft.
    function follow(text) {
      if (!form) { draw(board, name, text || name); return; }
      const textarea = form.querySelector('textarea');
      const from = board.dataset.text;
      const draft = textarea.value.trim() !== form.dataset.saved.trim();
      if (!draft) textarea.value = text;
      form.dataset.saved = text;
      textarea.dispatchEvent(new Event('input', { bubbles: true }));
      if (!draft) board.dispatchEvent(new CustomEvent('board:post', { bubbles: true, detail: { from, to: board.dataset.text } }));
    }

    async function poll() {
      try {
        const response = await fetch(status.dataset.stateUrl, {
          headers: etag ? { 'If-None-Match': etag } : {},
        });
        if (response.status === 200) {
          etag = response.headers.get('ETag');
          const state = await response.json();
          // remote.js keeps the Remote and the board list on it.
          document.dispatchEvent(new CustomEvent('display:state', { detail: state }));
          const found = state.boards.find(function (b) { return b.name === name; });
          // A GitHub board changes without a post.
          const moved = !form && found && 'text' in board.dataset && (found.message || name) !== board.dataset.text;
          if (found && (found.posted_at !== shown || moved)) {
            board.dataset.align = found.align || '';
            posted(status.querySelector('[data-posted]'), found.posted_at);
            shown = found.posted_at;
            follow(found.message);
          }
        }
      } catch (error) {
        // Offline, or the server's away: keep what's drawn and try again.
      }
    }

    poll();
    return setInterval(poll, Number(status.dataset.pollSeconds) * 1000);
  }

  const seen = new WeakSet();
  let timer;
  // Wire up what's new: at load, and after htmx swaps in another board.
  function start() {
    document.querySelectorAll('form[data-board-editor], [data-live-board]').forEach(function (el) {
      if (seen.has(el)) return;
      seen.add(el);
      if (el.dataset.liveBoard === undefined) editor(el);
      else { clearInterval(timer); timer = live(el); }
    });
  }
  document.addEventListener('htmx:afterSettle', start);

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();

  self.BoardPreview = { draw: draw, measure: measure, insert: insert, editor: editor, live: live, posted: posted };
})();
