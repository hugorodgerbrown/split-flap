# The display page is the TV's remote

Status: accepted (2026-11-30, RAS-152)

## Context

The TV's own remote (or keyboard) picks the board, turns auto-cycle on or
off, and sets the flip speed and sound. Those lived only in the TV's page:
the speed in its `localStorage`, the board and cycle in memory. From the
display page you could only turn the sound on and press Replay. Hugo sits
at a desk in the same room as the TV and wanted to work it from there,
because a TV remote is slow. A remote that can't tell you what the TV is
showing isn't much of one either.

[The TV polls a secret address](the-tv-polls-a-secret-address.md) made that
address read-only and set the poll to five seconds.

## Decision

- **The server keeps the TV's view**: which board it shows (`Display.board`,
  none meaning the first), `auto_cycle` and `speed`, with a counter,
  `view_version`, that every change moves on. They're in the state the TV
  already polls. The display page's Remote, Claude (`control_display`) and
  the TV all change them through `services.set_view`.
- **The TV follows a change made elsewhere** when `state.view.version` is
  newer than the one it's on, and **reports its own** (its remote, its keys,
  each turn of auto-cycle) to `POST /d/<uuid>/view.json`. The answer is the
  new version, so the TV can tell its own change from someone else's. While
  a report is on its way the TV ignores the view in its polls, so a poll
  answered before the report landed can't turn it back.
- **The secret address can now write, but only the view**: board, cycle,
  speed and sound. It can't post a message, rename or delete a board. It
  needs no CSRF token, because the TV carries no cookies for a forged
  request to ride on, and it's rate limited per display.
- **The TV polls every second.** A 304 is a few bytes, and a remote that
  takes five seconds to answer feels broken. Each poll notes when the TV was
  seen (`Display.seen_at`, written at most every five seconds), and the
  display page says "Living room is showing GitHub" while it's recent.
- **A new post turns a cycling TV to its board, and leaves a held one
  alone.** That moved from the TV's script to `post_message`, so every TV
  on the display agrees. With auto-cycle off, the board you picked stays.
- **Reload** (`Display.reloads`) reloads the TV's page, like Replay but for
  the page itself.
- The display page polls its own signed-in state (`/app/display/state.json`)
  with no ETag, since `seen_at` moves on while the TV's state doesn't.

## Consequences

- Anyone with the display link can change what the TV shows, as well as see
  it. That's the same trust as before for what matters (the messages), and
  the link is still only for your own screens.
- Two TVs on one display stay together: one cycling moves the other.
- Polling five times as often is five times the requests; each is the
  display and its boards (two queries) and a 304. If that ever matters,
  server-sent events are the next step, not a slower poll.
