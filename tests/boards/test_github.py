"""Tests for a board fed by GitHub: snapshots, what it shows, its endpoint and its page."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.contrib import admin
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.boards import github
from apps.boards.github import (
    NOTHING_OPEN,
    SnapshotError,
    clean_snapshot,
    event_message,
    list_pages,
    receive,
    view,
)
from apps.boards.layout import COLS, ROWS, rows_needed, tiles, wrap
from apps.boards.models import Board, Display, GitHubFeed
from apps.boards.services import BoardError, display_for, post_message, set_view
from apps.mcp.tools import ToolError, get_board, post_board_message
from tests.factories import BoardFactory, GitHubFeedFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fresh_rate_limits() -> None:
    """Each test starts with no requests counted against the endpoint."""
    cache.clear()


NOW = datetime(2026, 11, 30, 13, 0, tzinfo=UTC)


def pr(title: str = "Add a thing", checks: str = "passing", draft: bool = False) -> dict:
    """One pull request as a snapshot carries it."""
    return {"title": title, "draft": draft, "checks": checks}


def snapshot(**overrides: Any) -> dict[str, Any]:
    """A cleaned snapshot of hugo/split-flap with one PR and no event."""
    data = {"repo": "hugo/split-flap", "prs": [pr()], **overrides}
    return clean_snapshot(data)


def connected(user: Any) -> tuple[Board, str]:
    """Return the user's first board, connected to GitHub, and its token."""
    board = display_for(user).boards.get()
    return board, github.connect(board)


# ---- Snapshots ----


def test_a_snapshot_is_tidied() -> None:
    """Titles lose their runs of spaces, drafts are booleans and checks default to none."""
    cleaned = clean_snapshot(
        {
            "repo": " hugo/split-flap ",
            "taken_at": "2026-11-30T13:00:00Z",
            "event": {"kind": "opened", "title": "Add  a\nthing"},
            "prs": [{"title": "Add  a\nthing", "draft": 1}],
        }
    )
    assert cleaned["repo"] == "hugo/split-flap"
    assert cleaned["taken_at"] == NOW
    assert cleaned["event"] == {"kind": "opened", "title": "Add a thing"}
    assert cleaned["prs"] == [{"title": "Add a thing", "draft": True, "checks": "none"}]


def test_an_older_workflows_author_is_ignored() -> None:
    """A workflow from before RAS-153 still sends an author; it's dropped, not refused."""
    cleaned = clean_snapshot(
        {"event": {"kind": "merged", "title": "x", "author": "hugo"}, "prs": []}
    )
    assert cleaned["event"] == {"kind": "merged", "title": "x"}


@pytest.mark.parametrize(
    ("data", "says"),
    [
        ([], "JSON object"),
        ({"prs": "none"}, "prs must be a list"),
        ({"prs": [pr()] * 101}, "up to 100"),
        ({"prs": [{"title": "x", "checks": "green"}]}, "checks must be one of"),
        ({"prs": ["x"]}, "checks must be one of"),
        ({"prs": [{"title": 4}]}, "title must be a string"),
        ({"repo": 1, "prs": []}, "repo must be a string"),
        ({"prs": [], "event": {"kind": "closed"}}, "event.kind"),
        ({"prs": [], "taken_at": "yesterday"}, "taken_at"),
        ({"prs": [], "taken_at": "2026-11-30T13:00:00"}, "taken_at"),
    ],
)
def test_a_bad_snapshot_says_what_is_wrong(data: object, says: str) -> None:
    """Every mistake names the field, for whoever is editing the workflow."""
    with pytest.raises(SnapshotError, match=says):
        clean_snapshot(data)


def test_receive_replaces_the_last_snapshot() -> None:
    """Each snapshot is the whole truth: the old PRs go."""
    feed = GitHubFeedFactory.create()
    receive(feed, snapshot(prs=[pr("One"), pr("Two")]), NOW)
    receive(feed, snapshot(prs=[pr("Three")]), NOW)
    feed.refresh_from_db()
    assert [p["title"] for p in feed.prs] == ["Three"]
    assert feed.repo == "hugo/split-flap"
    assert feed.received_at == NOW


def test_an_older_snapshot_arriving_late_is_ignored() -> None:
    """Two runs can finish out of order; the board keeps the newer one."""
    feed = GitHubFeedFactory.create()
    assert receive(feed, snapshot(taken_at="2026-11-30T13:00:05Z", prs=[pr("New")]), NOW)
    assert not receive(feed, snapshot(taken_at="2026-11-30T13:00:00Z", prs=[pr("Old")]), NOW)
    feed.refresh_from_db()
    assert [p["title"] for p in feed.prs] == ["New"]


def test_an_older_runs_event_survives_a_newer_list() -> None:
    """A CI run's newer list landing first doesn't lose the PR run's event; its list loses."""
    feed = GitHubFeedFactory.create()
    receive(feed, snapshot(taken_at="2026-11-30T13:00:05Z", prs=[pr("New")]), NOW)
    event = {"kind": "opened", "title": "Add a thing"}
    late = snapshot(taken_at="2026-11-30T13:00:00Z", event=event, prs=[pr("Old")])
    assert receive(feed, late, NOW)
    feed.refresh_from_db()
    assert feed.event == event
    assert [p["title"] for p in feed.prs] == ["New"]
    older = {"kind": "merged", "title": "Older"}
    assert not receive(feed, snapshot(taken_at="2026-11-30T12:59:00Z", event=older), NOW)
    feed.refresh_from_db()
    assert feed.event == event


def test_an_event_turns_the_tv_to_the_board() -> None:
    """An event moves the board's posted_at, as any new post does; a plain update doesn't."""
    feed = GitHubFeedFactory.create()
    receive(feed, snapshot(), NOW)
    assert Board.objects.get(pk=feed.board_id).posted_at is None
    event = {"kind": "merged", "title": "Add a thing"}
    receive(feed, snapshot(event=event), NOW)
    feed.refresh_from_db()
    assert feed.event == event
    assert feed.event_at == NOW
    assert Board.objects.get(pk=feed.board_id).posted_at == NOW


def test_an_event_turns_a_cycling_display_to_the_board_and_leaves_a_held_one() -> None:
    """As with a post: a cycling display turns to the event's board; one holding a board stays."""
    feed = GitHubFeedFactory.create()
    board = Board.objects.select_related("display").get(pk=feed.board_id)
    other = BoardFactory.create(display=board.display, name="Weather", position=1)
    event = {"kind": "merged", "title": "Add a thing"}
    receive(feed, snapshot(prs=[pr("One")]), NOW)
    assert Display.objects.get(pk=board.display_id).board is None  # a plain update doesn't
    receive(feed, snapshot(event=event, taken_at="2026-11-30T13:00:01Z"), NOW)
    assert Display.objects.get(pk=board.display_id).board == board
    set_view(board.display, board=other, auto_cycle=False)
    receive(feed, snapshot(event=event, taken_at="2026-11-30T13:00:02Z"), NOW)
    assert Display.objects.get(pk=board.display_id).board == other


def test_a_snapshot_without_an_event_keeps_the_last_one() -> None:
    """A CI update a few seconds after a PR opens doesn't cut its minute short."""
    feed = GitHubFeedFactory.create()
    event = {"kind": "opened", "title": "Add a thing"}
    receive(feed, snapshot(event=event), NOW)
    receive(feed, snapshot(), NOW + timedelta(seconds=5))
    feed.refresh_from_db()
    assert feed.event == event
    assert view(feed.board, NOW + timedelta(seconds=10)).message.startswith("{g} PR OPENED")


# ---- What the board shows ----


def test_an_event_fills_the_board_centred_without_numbers() -> None:
    """Status, repo name and title; the author, owner and PR number stay off."""
    text = event_message("hugo/split-flap", {"kind": "opened", "title": "GitHub board integration"})
    assert text == "{g} PR OPENED {g}\nSPLIT-FLAP\nGitHub board\nintegration"
    assert "#" not in text
    merged = event_message("hugo/split-flap", {"kind": "merged", "title": "x"})
    assert merged == "{v} MERGED {v}\nSPLIT-FLAP\nx"


def test_a_long_event_still_fits() -> None:
    """A long title keeps three rows, so nothing is cut off on the TV."""
    text = event_message("o/" + "r" * 60, {"kind": "merged", "title": "word " * 40})
    assert len(text.splitlines()) == 5
    assert rows_needed(text) <= ROWS
    assert all(tiles(line) <= COLS for line in wrap(text))


def test_the_list_is_a_colour_then_a_title_per_row() -> None:
    """Green passing, yellow running, red failing, white for no checks or a draft."""
    pages = list_pages(
        [
            pr("Passing", "passing"),
            pr("Running", "running"),
            pr("Failing", "failing"),
            pr("Unchecked", "none"),
            pr("Draft", "failing", draft=True),
        ]
    )
    assert pages == ["{g} PASSING\n{y} RUNNING\n{r} FAILING\n{w} UNCHECKED\n{w} DRAFT"]


def test_a_long_title_is_cut_to_its_row() -> None:
    """A title takes the 20 tiles after its colour and the gap, so each PR is one row."""
    (page,) = list_pages([pr("A very long pull request title indeed")])
    assert page == "{g} A VERY LONG PULL REQ"
    assert tiles(page) == COLS
    assert rows_needed(page) == 1


def test_more_than_six_prs_page() -> None:
    """Six to a page; the seventh starts the next."""
    pages = list_pages([pr(f"PR {n}") for n in range(8)])
    assert len(pages) == 2
    assert pages[1] == "{g} PR 6\n{g} PR 7"


def test_view_of_a_board_without_github_is_its_message() -> None:
    """Every other board shows what it was given, centred, with no page."""
    board = BoardFactory.create(message="Hello")
    assert view(board) == github.Shown("Hello", "centre", "")


def test_view_before_the_first_snapshot_is_the_name() -> None:
    """A connected board waits with its name until its Action posts."""
    feed = GitHubFeedFactory.create()
    assert view(feed.board).message == ""


def test_view_shows_an_event_for_a_minute_then_the_list() -> None:
    """The event, centred, until 60 seconds have passed; then the list, from the top-left."""
    feed = GitHubFeedFactory.create()
    event = {"kind": "opened", "title": "Add a thing"}
    receive(feed, snapshot(event=event), NOW)
    feed.refresh_from_db()
    during = view(feed.board, NOW + timedelta(seconds=59))
    assert during.message.startswith("{g} PR OPENED {g}")
    assert during.align == "centre"
    after = view(feed.board, NOW + timedelta(seconds=60))
    assert after == github.Shown("{g} ADD A THING", "left", "")


def test_view_turns_pages_every_fifteen_seconds() -> None:
    """Seven PRs make two pages, each shown for 15 seconds, numbered on the bezel."""
    feed = GitHubFeedFactory.create()
    receive(feed, snapshot(prs=[pr(f"PR {n}") for n in range(7)]), NOW)
    feed.refresh_from_db()
    start = datetime.fromtimestamp(1_800_000_000 // 30 * 30, UTC)
    first, second = view(feed.board, start), view(feed.board, start + timedelta(seconds=15))
    assert first.page == "1 / 2"
    assert second.page == "2 / 2"
    assert second.message == "{g} PR 6"
    assert view(feed.board, start + timedelta(seconds=30)).page == "1 / 2"


def test_view_with_nothing_open_says_so() -> None:
    """No open PRs is said, not left blank."""
    feed = GitHubFeedFactory.create()
    receive(feed, snapshot(prs=[]), NOW)
    feed.refresh_from_db()
    assert view(feed.board).message == NOTHING_OPEN


def test_the_tv_state_carries_the_list(client: Client, user: Any) -> None:
    """The TV is told the list, that it's left-aligned, and the page."""
    board, _ = connected(user)
    receive(board.github, snapshot(prs=[pr("One"), pr("Two", "failing")]))
    state = client.get(reverse("tv:state", args=[board.display.uuid])).json()
    assert state["boards"][0] | {"posted_at": None} == {
        "uuid": str(board.uuid),
        "name": "Home",
        "message": "{g} ONE\n{r} TWO",
        "align": "left",
        "page": "",
        "posted_at": None,
    }


# ---- Tokens ----


def test_connect_keeps_only_a_hash_of_the_token(user: Any) -> None:
    """The token is shown once and kept as its SHA-256."""
    board, token = connected(user)
    feed = GitHubFeed.objects.get(board=board)
    assert token.startswith("rfl_")
    assert feed.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in feed.token_hash


def test_a_new_token_stops_the_old_one(user: Any) -> None:
    """Connecting again rotates the token on the same feed."""
    board, old = connected(user)
    new = github.connect(board)
    feed = GitHubFeed.objects.get(board=board)
    assert github.token_matches(feed, new)
    assert not github.token_matches(feed, old)
    assert GitHubFeed.objects.count() == 1


def test_disconnect_gives_the_board_its_message_back(user: Any) -> None:
    """Without its feed the board shows and takes messages again."""
    board, _ = connected(user)
    github.disconnect(board)
    post_message(display_for(user), "Back")
    assert view(Board.objects.get(pk=board.pk)).message == "Back"


def test_messages_are_refused_while_connected(user: Any) -> None:
    """You or Claude can't type over a GitHub board: the next snapshot would anyway."""
    connected(user)
    with pytest.raises(BoardError, match="GitHub"):
        post_message(display_for(user), "Hi")
    with pytest.raises(ToolError, match="GitHub"):
        post_board_message(user, {"text": "Hi"})


def test_get_board_reads_the_list(user: Any) -> None:
    """Claude reads back what the TV shows."""
    board, _ = connected(user)
    receive(board.github, snapshot())
    assert get_board(user, {})["message"] == "{g} ADD A THING"


def test_feeds_belong_to_their_owner(user: Any) -> None:
    """for_user finds only the feeds on the user's own boards."""
    board, _ = connected(user)
    GitHubFeedFactory.create()
    assert list(GitHubFeed.objects.for_user(user)) == [board.github]


def test_to_string_and_admin() -> None:
    """A feed reads as its repo on its board; the admin never shows the token."""
    feed = GitHubFeedFactory.create(board__name="PRs")
    assert feed.to_string() == "GitHub on PRs"
    feed.repo = "hugo/split-flap"
    assert feed.to_string() == "hugo/split-flap on PRs"
    assert "token_hash" not in list(admin.site._registry[GitHubFeed].fields or ())


# ---- The endpoint ----


def post(client: Client, board: Board, data: object, token: str | None) -> Any:
    """Post ``data`` to ``board``'s endpoint as JSON, with ``token`` if given."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    body = data if isinstance(data, bytes) else json.dumps(data)
    return client.post(
        reverse("api:github", args=[board.uuid]),
        body,
        content_type="application/json",
        headers=headers,
    )


def test_the_action_posts_a_snapshot(client: Client, user: Any) -> None:
    """With its token, a snapshot lands and the answer says what the board shows."""
    board, token = connected(user)
    data = {"repo": "hugo/split-flap", "prs": [pr()]}
    response = post(client, board, data, token)
    assert response.status_code == 200
    assert response.json() == {"applied": True, "shows": "{g} ADD A THING"}
    assert response["Cache-Control"] == "no-store"


@pytest.mark.parametrize("token", [None, "wrong", "rfl_nope"])
def test_a_missing_or_wrong_token_is_refused(client: Client, user: Any, token: str) -> None:
    """Nothing changes without the board's token."""
    board, _ = connected(user)
    response = post(client, board, {"prs": [pr()]}, token)
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Bearer"
    assert GitHubFeed.objects.get(board=board).received_at is None


def test_another_boards_token_is_refused(client: Client, user: Any) -> None:
    """A token works only for its own board."""
    board, _ = connected(user)
    other = BoardFactory.create()
    other_token = github.connect(other)
    assert post(client, board, {"prs": []}, other_token).status_code == 401


def test_an_unconnected_board_looks_like_a_wrong_token(client: Client, user: Any) -> None:
    """A board without GitHub answers as a wrong token does, so boards can't be probed."""
    board = display_for(user).boards.get()
    assert post(client, board, {"prs": []}, "rfl_x").status_code == 401


def test_a_token_needs_the_bearer_scheme(client: Client, user: Any) -> None:
    """The token goes in Authorization as Bearer, nowhere else."""
    board, token = connected(user)
    response = client.post(
        reverse("api:github", args=[board.uuid]),
        json.dumps({"prs": []}),
        content_type="application/json",
        headers={"Authorization": f"Basic {token}"},
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("body", "says"),
    [(b"{not json", "valid JSON"), (b"\xff", "valid JSON"), ({"prs": 1}, "prs must be a list")],
)
def test_a_bad_snapshot_is_a_400(client: Client, user: Any, body: object, says: str) -> None:
    """A malformed body says what's wrong."""
    board, token = connected(user)
    response = post(client, board, body, token)
    assert response.status_code == 400
    assert says in response.json()["error"]


def test_a_huge_snapshot_is_refused(client: Client, user: Any) -> None:
    """A body over the limit is a 413."""
    board, token = connected(user)
    response = post(client, board, b"[" + b" " * (129 * 1024) + b"]", token)
    assert response.status_code == 413


def test_snapshots_are_rate_limited(client: Client, user: Any, settings: Any) -> None:
    """A runaway workflow gets a 429 after 30 a minute."""
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    board, token = connected(user)
    codes = {post(client, board, {"prs": []}, token).status_code for _ in range(31)}
    assert codes == {200, 429}


def test_posts_without_the_token_dont_use_the_boards_quota(
    client: Client, user: Any, settings: Any
) -> None:
    """Someone who knows a public repo's board address can't keep its Action out."""
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    board, token = connected(user)
    for _ in range(40):
        post(client, board, {"prs": []}, "wrong")
    assert post(client, board, {"prs": []}, token).status_code == 200


def test_one_address_is_limited_with_or_without_a_token(
    client: Client, user: Any, settings: Any
) -> None:
    """Guessing tokens from one address stops at 120 a minute."""
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    board, _ = connected(user)
    codes = {post(client, board, {"prs": []}, "wrong").status_code for _ in range(121)}
    assert codes == {401, 429}


def test_the_endpoint_takes_only_posts(client: Client, user: Any) -> None:
    """A GET is a 405."""
    board, _ = connected(user)
    assert client.get(reverse("api:github", args=[board.uuid])).status_code == 405


def test_the_endpoint_needs_no_csrf_token(user: Any) -> None:
    """The Action has no session or cookie, so CSRF doesn't apply."""
    board, token = connected(user)
    client = Client(enforce_csrf_checks=True)
    assert post(client, board, {"prs": []}, token).status_code == 200


# ---- The display page ----


def test_connecting_shows_the_token_and_workflow_once(signed_in: Client, user: Any) -> None:
    """The post draws the page with the token and the board's workflow; a reload doesn't."""
    board = display_for(user).boards.get()
    response = signed_in.post(reverse("boards:github", args=[board.uuid]))
    assert response.status_code == 200
    content = response.content.decode()
    feed = GitHubFeed.objects.get(board=board)
    token = content.split('id="github-token">')[1].split("<")[0]
    assert github.token_matches(feed, token)
    endpoint = f"http://testserver{reverse('api:github', args=[board.uuid])}"
    assert f"RIFFLE_URL: {endpoint}" in content
    assert "__RIFFLE_URL__" not in content
    again = signed_in.get(reverse("boards:manage")).content.decode()
    assert token not in again
    assert "GitHub pull requests" in again
    assert "data-board-editor" not in again


def test_an_unconnected_board_offers_github(signed_in: Client) -> None:
    """Every other board keeps its editor, with the offer to connect below it."""
    content = signed_in.get(reverse("boards:manage")).content.decode()
    assert "data-board-editor" in content
    assert "Show GitHub pull requests" in content


def test_the_page_says_what_the_feed_last_sent(signed_in: Client, user: Any) -> None:
    """Once the Action has posted, the page names the repo and counts its PRs."""
    board, _ = connected(user)
    receive(board.github, snapshot(prs=[pr(), pr()]), timezone.now())
    content = signed_in.get(reverse("boards:manage")).content.decode()
    assert "<strong>hugo/split-flap</strong>: 2 open pull requests" in content
    assert 'data-align="left"' in content


def test_disconnecting_from_the_page(signed_in: Client, user: Any) -> None:
    """Disconnect removes the feed and goes back to the board."""
    board, _ = connected(user)
    response = signed_in.post(reverse("boards:github_disconnect", args=[board.uuid]))
    assert response.status_code == 302
    assert not GitHubFeed.objects.exists()


def test_a_message_posted_to_a_github_board_is_refused(signed_in: Client, user: Any) -> None:
    """A stale editor posting to a board connected meanwhile gets the reason, not a 500."""
    board, _ = connected(user)
    response = signed_in.post(reverse("boards:message", args=[board.uuid]), {"text": "Hi"})
    assert response.status_code == 400
    assert "GitHub" in response.content.decode()


def test_only_the_owner_can_connect(signed_in: Client) -> None:
    """Someone else's board is a 404."""
    other = BoardFactory.create()
    assert signed_in.post(reverse("boards:github", args=[other.uuid])).status_code == 404
    assert signed_in.post(reverse("boards:github_disconnect", args=[other.uuid])).status_code == 404
    assert not GitHubFeed.objects.exists()


def test_the_workflow_reads_with_the_address_filled_in() -> None:
    """The workflow file is the board's own, with its endpoint in place."""
    text = github.workflow("https://riffle.example/api/boards/x/github")
    assert "RIFFLE_URL: https://riffle.example/api/boards/x/github" in text
    assert "secrets.RIFFLE_TOKEN" in text
    assert "pull_request_target" in text
