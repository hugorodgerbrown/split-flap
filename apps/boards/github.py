"""A board that shows one GitHub repo's pull requests.

A GitHub Action in the repo (apps/boards/github_workflow.yml) posts a
snapshot of the repo's open pull requests whenever one changes or its checks
finish. Riffle never calls GitHub: each snapshot is the whole truth and
replaces the last (docs/decisions/github-pushes-snapshots-to-a-board.md).

What the board shows is worked out when it's read:

- for a minute after a PR is opened or merged, that event, centred;
- then the open PRs, one a row from the top-left corner: a colour tile for
  its checks, a blank tile, its title. More than a board's six rows turn as
  pages every 15 seconds, and the TV shows "x / y" on its bezel.

PR numbers appear nowhere on the board.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.boards.layout import CENTRE, COLS, LEFT, ROWS, parse, wrap

if TYPE_CHECKING:
    from apps.boards.models import Board, GitHubFeed

logger = logging.getLogger(__name__)

# How long an opened or merged PR fills the board before the list comes back.
EVENT_SECONDS = 60
# How long each page of the list shows.
PAGE_SECONDS = 15
# The most pull requests a snapshot may carry; GitHub's own page size.
MAX_PRS = 100
# Longest title or login kept from a snapshot; the board shows far less.
MAX_TEXT = 300

# The colour tile for each state of a PR's checks; a draft is white whatever they say.
CHECK_COLOURS = {"passing": "g", "running": "y", "failing": "r", "none": "w"}
EVENTS = {"opened": "{g} PR OPENED {g}", "merged": "{v} MERGED {v}"}

# Shown on a connected board with no open pull requests.
NOTHING_OPEN = "NO OPEN PULL REQUESTS"


# What's wrong with a snapshot, worded for whoever wrote the workflow. The
# endpoint answers with these fixed strings, never with an exception's text.
PROBLEMS = {
    "object": "Send a JSON object.",
    "repo": "repo must be a string.",
    "taken_at": "taken_at must be an ISO 8601 time with a zone.",
    "event": f"event.kind must be one of {', '.join(EVENTS)}.",
    "event.title": "event.title must be a string.",
    "event.author": "event.author must be a string.",
    "prs": f"prs must be a list of up to {MAX_PRS} pull requests.",
    "checks": f"Each PR's checks must be one of {', '.join(CHECK_COLOURS)}.",
    "title": "title must be a string.",
}


class SnapshotError(ValueError):
    """A snapshot that can't be used; ``problem`` is its key in PROBLEMS."""

    def __init__(self, problem: str) -> None:
        """Keep which problem it is, and read as its wording."""
        super().__init__(PROBLEMS[problem])
        self.problem = problem


@dataclass(frozen=True)
class Shown:
    """What a board shows now: its message, how it's laid out, and the page."""

    message: str
    align: str = CENTRE
    page: str = ""


# The workflow a repo adds, with __RIFFLE_URL__ where its board's address goes.
WORKFLOW = Path(__file__).with_name("github_workflow.yml")


def workflow(url: str) -> str:
    """Return the workflow file for the board whose Action posts to ``url``."""
    return WORKFLOW.read_text().replace("__RIFFLE_URL__", url)


def new_token() -> str:
    """Return a fresh token for a board's Action: 256 random bits."""
    return f"rfl_{secrets.token_urlsafe(32)}"


def hash_token(token: str) -> str:
    """Return the hash a token is kept as."""
    return hashlib.sha256(token.encode()).hexdigest()


def token_matches(feed: GitHubFeed, token: str) -> bool:
    """Return whether ``token`` is ``feed``'s, comparing in constant time."""
    return hmac.compare_digest(feed.token_hash, hash_token(token))


def connect(board: Board) -> str:
    """Connect ``board`` to GitHub, or give it a new token; return the token, shown once."""
    from apps.boards.models import GitHubFeed

    token = new_token()
    GitHubFeed.objects.update_or_create(board=board, defaults={"token_hash": hash_token(token)})
    logger.info("Connected board %s to GitHub", board.pk)
    return token


def disconnect(board: Board) -> None:
    """Stop ``board`` showing GitHub: its token stops working and it shows its message again."""
    from apps.boards.models import GitHubFeed

    GitHubFeed.objects.filter(board=board).delete()
    logger.info("Disconnected board %s from GitHub", board.pk)


def _text(value: object, field: str) -> str:
    """Return ``value`` as a tidy single line, or raise SnapshotError naming ``field``."""
    if not isinstance(value, str):
        raise SnapshotError(field)
    return " ".join(value.split())[:MAX_TEXT]


def clean_snapshot(data: object) -> dict[str, Any]:
    """Return the snapshot ``data`` checked and tidied, or raise SnapshotError.

    A snapshot is ``{"repo", "taken_at"?, "event"?: {"kind", "title", "author"},
    "prs": [{"title", "draft", "checks"}]}``, newest PR first.
    """
    if not isinstance(data, dict):
        raise SnapshotError("object")
    repo = _text(data.get("repo", ""), "repo")[:140]
    taken_at = None
    if data.get("taken_at") is not None:
        taken_at = parse_datetime(str(data["taken_at"]))
        if taken_at is None or taken_at.tzinfo is None:
            raise SnapshotError("taken_at")
    event = data.get("event")
    if event is not None:
        if not isinstance(event, dict) or event.get("kind") not in EVENTS:
            raise SnapshotError("event")
        event = {
            "kind": event["kind"],
            "title": _text(event.get("title", ""), "event.title"),
            "author": _text(event.get("author", ""), "event.author"),
        }
    prs = data.get("prs")
    if not isinstance(prs, list) or len(prs) > MAX_PRS:
        raise SnapshotError("prs")
    cleaned = []
    for pr in prs:
        if not isinstance(pr, dict) or pr.get("checks", "none") not in CHECK_COLOURS:
            raise SnapshotError("checks")
        cleaned.append(
            {
                "title": _text(pr.get("title", ""), "title"),
                "draft": bool(pr.get("draft", False)),
                "checks": pr.get("checks", "none"),
            }
        )
    return {"repo": repo, "taken_at": taken_at, "event": event, "prs": cleaned}


def receive(feed: GitHubFeed, snapshot: dict[str, Any], now: datetime | None = None) -> bool:
    """Put a cleaned ``snapshot`` on ``feed``'s board; return False if it held nothing newer.

    Runs can finish out of order, so the list and the event are each kept
    only if the snapshot was taken after the ones already held: a CI run's
    newer list arriving first doesn't lose an older run's PR event. An
    event moves the board's ``posted_at`` and, as any new post does, turns a
    cycling TV to the board.
    """
    from apps.boards.models import Board, GitHubFeed

    now = now or timezone.now()
    taken_at = snapshot["taken_at"]

    def newer(than: datetime | None) -> bool:
        return not (taken_at and than and taken_at < than)

    with transaction.atomic():
        feed = GitHubFeed.objects.select_for_update().get(pk=feed.pk)
        fresh_list = newer(feed.taken_at)
        fresh_event = bool(snapshot["event"]) and newer(feed.event_taken_at)
        if not (fresh_list or fresh_event):
            return False
        feed.received_at = now
        fields = ["received_at", "updated_at"]
        if fresh_list:
            feed.repo = snapshot["repo"] or feed.repo
            feed.prs = snapshot["prs"]
            feed.taken_at = taken_at
            fields += ["repo", "prs", "taken_at"]
        if fresh_event:
            feed.event, feed.event_at, feed.event_taken_at = snapshot["event"], now, taken_at
            fields += ["event", "event_at", "event_taken_at"]
            Board.objects.filter(pk=feed.board_id).update(posted_at=now, updated_at=now)
        feed.save(update_fields=fields)
    if fresh_event:
        _turn_to(feed.board_id)
    return True


def _turn_to(board_id: int) -> None:
    """Turn a cycling display to the board an event landed on, as a new post does."""
    from apps.boards.models import Board
    from apps.boards.services import set_view

    board = Board.objects.select_related("display").get(pk=board_id)
    if board.display.auto_cycle:
        set_view(board.display, board=board)


def _cut(text: str, tiles: int) -> str:
    """Return ``text`` cut to its first ``tiles`` tiles."""
    return "".join(parse(text)[:tiles]).strip()


def event_message(repo: str, event: dict[str, str]) -> str:
    """Return the board for an opened or merged PR: status, repo, title, author."""
    name = repo.rsplit("/", 1)[-1]
    title = wrap(event["title"])[:2]
    lines = [EVENTS[event["kind"]], _cut(name, COLS), *title]
    if event["author"]:
        lines.append(_cut(f"BY {event['author']}", COLS))
    return "\n".join(line for line in lines if line)


def list_pages(prs: list[dict[str, Any]]) -> list[str]:
    """Return the list of ``prs`` as pages, a board's rows each, one PR a row."""
    rows = []
    for pr in prs:
        colour = "w" if pr["draft"] else CHECK_COLOURS[pr["checks"]]
        # The colour tile and a blank leave the title the rest of the row.
        rows.append(f"{{{colour}}} {_cut(pr['title'], COLS - 2)}".rstrip())
    return ["\n".join(rows[i : i + ROWS]) for i in range(0, len(rows), ROWS)]


def view(board: Board, now: datetime | None = None) -> Shown:
    """Return what ``board`` shows at ``now``: its message, or its GitHub event or list."""
    from apps.boards.models import GitHubFeed

    try:
        feed = board.github
    except GitHubFeed.DoesNotExist:
        return Shown(board.message)
    if feed.received_at is None:
        return Shown("")
    now = now or timezone.now()
    if feed.event and feed.event_at and now - feed.event_at < timedelta(seconds=EVENT_SECONDS):
        return Shown(event_message(feed.repo, feed.event))
    pages = list_pages(feed.prs)
    if not pages:
        return Shown(NOTHING_OPEN)
    index = int(now.timestamp() // PAGE_SECONDS) % len(pages)
    page = f"{index + 1} / {len(pages)}" if len(pages) > 1 else ""
    return Shown(pages[index], LEFT, page)
