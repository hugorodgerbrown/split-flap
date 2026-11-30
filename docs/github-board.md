# A board for a GitHub repo's pull requests

A board can follow one GitHub repo. When a PR is opened (or marked ready
for review) or merged, the whole board shows it for a minute:

```
{g} PR OPENED {g}
SPLIT-FLAP
GITHUB BOARD
INTEGRATION
```

The title gets up to three rows. The author isn't shown: every PR on the
board is the owner's.

The rest of the time it lists the open PRs, newest first, one per row
from the top-left corner. Each row is a colour tile, a blank tile, then
up to 20 tiles of title:

| Tile   | Meaning                  |
| ------ | ------------------------ |
| green  | checks passing           |
| yellow | checks running           |
| red    | checks failing           |
| white  | a draft, or no checks    |

When there are more than six PRs, the list shows six at a time, turns
the page every 15 seconds, and the TV shows `1 / 3` at the right of its
bezel. PR numbers appear nowhere on the board. Why it works this way:
[decisions/github-pushes-snapshots-to-a-board.md](decisions/github-pushes-snapshots-to-a-board.md).

## Setting it up

1. On the display page, pick the board and press **Connect … to GitHub**.
   The page then shows a token and a workflow file, **once**.
2. In the repo, go to Settings, then Secrets and variables, then Actions.
   Add the token as a secret called `RIFFLE_TOKEN`.
3. Save the workflow as `.github/workflows/riffle.yml`. Under
   `workflow_run.workflows`, list your CI workflows' `name:`s, so each
   PR's colour follows CI. Then commit it.
4. Open or update a PR. The board picks it up within about 30 seconds.

If the token is lost or leaked, press **New token**: the old one stops
working straight away. **Disconnect GitHub** stops the feed, and the board
goes back to taking messages.

## How it works

The workflow (`apps/boards/github_workflow.yml`, with the board's address
filled in) runs on `pull_request_target`, `workflow_run` and `status`.
It reads the open PRs and each one's check runs and commit status with
the job's own `GITHUB_TOKEN`, then posts one snapshot:

```json
{
  "repo": "owner/name",
  "taken_at": "2026-11-30T13:00:00Z",
  "event": {"kind": "opened", "title": "…"},
  "prs": [{"title": "…", "draft": false, "checks": "passing"}]
}
```

`event` is `null` unless a PR was just opened or merged. An event's
`author`, which older copies of the workflow send, is accepted and ignored. `checks` is one of
`passing`, `running`, `failing` or `none`.

The endpoint, `POST /api/boards/<board uuid>/github`:

- needs `Authorization: Bearer <token>`. A missing or wrong token, or a
  board that isn't connected, gets the same 401;
- takes up to 128 KB and 100 PRs, and up to 30 snapshots a minute per
  board (a 429 past that);
- ignores a snapshot whose `taken_at` is older than the one it already
  has, since two runs can finish out of order;
- answers `{"applied": true, "shows": "<what the board shows now>"}`.

The workflow uses `pull_request_target` so that PRs from forks reach the
board too. That's safe only because the workflow never checks out or
runs the PR's code. Keep it that way if you edit it.
