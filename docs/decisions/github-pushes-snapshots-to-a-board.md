# GitHub pushes snapshots to a board

Status: accepted (2026-11-30)

## Context

People want a board that follows one repo's pull requests: the moment
one is opened or merged, then the open ones with how their checks are
doing (RAS-151). Riffle could hear from GitHub in two ways: a repo
webhook, where GitHub sends Riffle each event signed with a shared
secret, or a GitHub Action in the repo that reads the PRs itself and
posts them. A GitHub App was ruled out early: an install flow and app
keys is a lot to run for one person following one repo.

With a webhook, Riffle would parse three kinds of event and keep its own
copy of every open PR and its checks in step with them. A lost delivery
would leave the board wrong until the next event about that PR came
along.

## Decision

A GitHub Action in the repo (`apps/boards/github_workflow.yml`) posts a
snapshot of all the open PRs and their checks, plus the event that
triggered it if a PR was just opened or merged. It posts to
`POST /api/boards/<board uuid>/github` with a bearer token. Each
snapshot replaces the last one. Riffle never calls GitHub and holds no
GitHub credentials. What the board shows (the event for a minute, then
the list in pages) is worked out from the latest snapshot whenever the
board is read.

This extends [boards show what they're given](boards-show-what-theyre-given.md):
the repo pushes and Riffle fetches nothing. It is the first board whose
text Riffle composes instead of storing it as posted.

## Consequences

- A missed run fixes itself: the next snapshot is the whole truth.
- The server has no event parsing, signature checks or PR history; the
  only GitHub-specific code is laying the snapshot out.
- An update reaches the TV 10 to 30 seconds after the change while the
  runner starts, and each one costs a few Actions minutes on a private
  repo.
- The workflow has to name the repo's CI workflows under `workflow_run`
  for the colours to follow CI. GitHub doesn't start a workflow for
  check suites that other Actions created.
- The token is kept only as a hash, like sign-in secrets. It's shown once,
  and connecting again replaces it.
- A connected board takes no messages from the app or MCP, since the next
  snapshot would replace them anyway.
- Boards gain a left-aligned layout (`layout.py`, `flaptext.js`), used
  only by this list, and a page indicator on the TV's bezel.
