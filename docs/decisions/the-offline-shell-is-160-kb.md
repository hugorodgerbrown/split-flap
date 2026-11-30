# The offline shell is 160 KB, not 150

Status: proposed (2026-11-30, RAS-152)

## Context

The template holds the files the service worker precaches to 150 KB
(`tests/test_performance.py`, `docs/performance.md`). Riffle's shell carries
more than the template's: the board's stylesheet, its font, its pictograms
and the preview script, so the display page draws offline. Before RAS-152 it
stood at 149,979 bytes, 21 short of the budget, so any new part of the app's
stylesheet broke it. The Remote's script isn't precached (it works only
online), but its stylesheet rules are in `app.css` like every component.

## Decision

Riffle's budget is 160 KB. It's still a budget: the test fails past it.

## Consequences

- The first launch offline downloads about 1 KB more today, and has room to
  grow by 10 KB before the next look.
- This is a deliberate difference from the template, so `copier update` may
  flag the line in `tests/test_performance.py`; keep Riffle's number.
