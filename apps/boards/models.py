"""Displays and boards.

A Display is what one TV shows. Its uuid is the secret in the TV's address
(``/d/<uuid>/``), so the TV needs no sign-in. Each display holds named
Boards, and each board shows only the message it was last given: there are
no feeds here. Anything live (news, weather) is pushed to a board from
outside, by a person or a Claude Routine; a GitHubFeed board is pushed
snapshots of a repo's pull requests by the repo's own Action.
"""

from __future__ import annotations

import hashlib

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import BaseModel

# Longest message a board takes: six rows of 22 tiles, with room for the
# {r}-style colour codes and line breaks that don't take a tile each.
MAX_MESSAGE_LENGTH = 400


# Longest board name; short enough to read on the TV's engraved label.
MAX_NAME_LENGTH = 40

# Most boards one display holds: the TV picks the first nine by number key,
# and a cycle much longer than this is never seen through.
MAX_BOARDS = 12

# The board a new display starts with.
FIRST_BOARD_NAME = "Home"

# How far the display page's Sound timing setting can hold the flaps back, and
# its step: enough for a soundbar or receiver, in steps an ear can tell apart.
MAX_SOUND_DELAY_MS = 500
SOUND_DELAY_STEP_MS = 50
SOUND_DELAYS_MS = tuple(range(0, MAX_SOUND_DELAY_MS + 1, SOUND_DELAY_STEP_MS))

# The TV's flip speeds, slowest first, as its own Speed buttons name them.
SPEEDS = ("Slow", "Normal", "Fast")
NORMAL_SPEED = 1


class DisplayQuerySet(models.QuerySet["Display"]):
    """Queries over displays."""

    def for_user(self, user: AbstractBaseUser) -> DisplayQuerySet:
        """Return the displays ``user`` owns."""
        return self.filter(owner=user)


class Display(BaseModel):
    """One split-flap display, as a TV shows it."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=60, default="Living room")
    # Whether the TV plays the flap sound. Browsers start it at the TV's first
    # tap or key press, so "on" means "as soon as the browser allows".
    sound = models.BooleanField(default=False)
    # How long the TV holds the flaps back so each clack is heard with its flap,
    # on top of the delay the browser reports: a soundbar's delay is unseen.
    sound_delay_ms = models.PositiveSmallIntegerField(default=0)
    # Bumped by the display page's Replay button; the TV flips its board again
    # whenever it changes.
    replays = models.PositiveIntegerField(default=0)
    # Bumped by the display page's Reload button; the TV reloads its page.
    reloads = models.PositiveIntegerField(default=0)
    # What the TV is showing, kept by whichever was used last: the display
    # page's Remote, Claude, or the TV's own remote, which reports back.
    # No board means the first.
    board = models.ForeignKey(
        "Board", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    auto_cycle = models.BooleanField(default=True)
    speed = models.PositiveSmallIntegerField(default=NORMAL_SPEED)
    # Bumped by every change to the four settings above, so a TV can tell a
    # change made elsewhere from the echo of its own.
    view_version = models.PositiveIntegerField(default=0)
    # When the TV last asked for its state; the display page says so.
    seen_at = models.DateTimeField(null=True, blank=True)

    objects = DisplayQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        """Model metadata."""

        ordering = ["created_at", "id"]

    def to_string(self) -> str:
        """Return the display's name."""
        return self.name

    def shown_board(self) -> Board | None:
        """Return the board the TV is showing: the one it holds, or the first."""
        boards = list(self.boards.all())
        return next((b for b in boards if b.pk == self.board_id), boards[0] if boards else None)

    def view(self) -> dict[str, object]:
        """Return what the TV shows and how: its board, cycle and speed."""
        shown = self.shown_board()
        return {
            "board": str(shown.uuid) if shown else None,
            "auto_cycle": self.auto_cycle,
            "speed": self.speed,
            "version": self.view_version,
        }

    def state(self) -> dict[str, object]:
        """Return what the TV needs to draw every board, and a version for caching.

        ``seen_at`` is left out of the version: it changes with every poll.
        """
        boards = [{"uuid": str(b.uuid), **b.as_json()} for b in self.boards.all()]
        view = self.view()
        settings_ = (self.sound, self.sound_delay_ms, self.replays, self.reloads, view)
        version = hashlib.sha256(repr((settings_, boards)).encode()).hexdigest()[:16]
        return {
            "name": self.name,
            "sound": self.sound,
            "sound_delay_ms": self.sound_delay_ms,
            "replays": self.replays,
            "reloads": self.reloads,
            "view": view,
            "boards": boards,
            "version": version,
        }


class BoardQuerySet(models.QuerySet["Board"]):
    """Queries over boards."""

    def for_user(self, user: AbstractBaseUser) -> BoardQuerySet:
        """Return the boards on displays ``user`` owns."""
        return self.filter(display__owner=user)

    def named(self, name: str) -> BoardQuerySet:
        """Return the boards called ``name``, ignoring case and outer spaces."""
        return self.filter(name__iexact=name.strip())


class Board(BaseModel):
    """One board on a display: a name and the message it was last given.

    An empty message means the TV shows the board's name.
    """

    display = models.ForeignKey(Display, on_delete=models.CASCADE, related_name="boards")
    name = models.CharField(max_length=MAX_NAME_LENGTH)
    position = models.PositiveSmallIntegerField(default=0)
    message = models.TextField(max_length=MAX_MESSAGE_LENGTH, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    objects = BoardQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        """Model metadata."""

        ordering = ["display", "position", "id"]
        constraints = [
            models.UniqueConstraint("display", Lower("name"), name="one_board_per_name"),
        ]

    def to_string(self) -> str:
        """Return the board's name and display."""
        return f"{self.name} on {self.display}"

    def as_json(self) -> dict[str, object]:
        """Return the board as the TV and the MCP tools see it.

        A board fed by GitHub works out what it shows now (apps/boards/github.py),
        so the TV turns its list's pages, and drops an event after its minute,
        at the poll that falls due.
        """
        from apps.boards.github import view

        shown = view(self)
        return {
            "name": self.name,
            "message": shown.message,
            "align": shown.align,
            "page": shown.page,
            "posted_at": self.posted_at.isoformat() if self.posted_at else None,
        }


class GitHubFeedQuerySet(models.QuerySet["GitHubFeed"]):
    """Queries over GitHub feeds."""

    def for_user(self, user: AbstractBaseUser) -> GitHubFeedQuerySet:
        """Return the feeds on boards ``user`` owns."""
        return self.filter(board__display__owner=user)


class GitHubFeed(BaseModel):
    """A board fed by one GitHub repo's pull requests.

    A GitHub Action in the repo posts a snapshot of its open pull requests
    (docs/github-board.md); each one replaces the last, so nothing here is
    history. The Action's token is kept only as a hash.
    """

    board = models.OneToOneField(Board, on_delete=models.CASCADE, related_name="github")
    token_hash = models.CharField(max_length=64, unique=True)
    # "owner/name", as the last snapshot gave it.
    repo = models.CharField(max_length=140, blank=True)
    # The open pull requests, newest first: {"title", "draft", "checks"} each.
    prs = models.JSONField(default=list, blank=True)
    # The last PR opened or merged, {"kind", "title", "author"}, and when it came.
    event = models.JSONField(null=True, blank=True)
    event_at = models.DateTimeField(null=True, blank=True)
    # When the snapshot was taken, by the Action's clock, so an older one
    # arriving late is ignored.
    taken_at = models.DateTimeField(null=True, blank=True)
    # When the snapshot carrying the event was taken, kept apart from the list's.
    event_taken_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)

    objects = GitHubFeedQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        """Model metadata."""

        ordering = ["created_at", "id"]

    def to_string(self) -> str:
        """Return the repo and the board it feeds."""
        return f"{self.repo or 'GitHub'} on {self.board.name}"
