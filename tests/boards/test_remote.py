"""Tests for the display's Remote: what the TV shows and how, set from the app or the TV."""

import json
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.boards.models import Display
from apps.boards.services import (
    SEEN_EVERY_SECONDS,
    delete_board,
    display_for,
    mark_seen,
    post_message,
    reload,
    set_view,
)
from apps.boards.views import VIEW_REPORTS_PER_MINUTE
from tests.factories import BoardFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def boards(user: Any) -> tuple[Display, Any, Any]:
    """The user's display with Home first and a Weather board after it."""
    display = display_for(user)
    weather = BoardFactory.create(display=display, name="Weather", position=1)
    return display_for(user), display.boards.get(name="Home"), weather


def view_url(display: Display) -> str:
    """Return the address the TV reports to."""
    return reverse("tv:view", args=[display.uuid])


# The services


def test_a_new_display_cycles_at_normal_speed_from_its_first_board(boards: Any) -> None:
    """With nothing chosen yet, the TV shows the first board, cycling at Normal."""
    display, home, _ = boards
    assert display.shown_board() == home
    assert display.view() == {
        "board": str(home.uuid),
        "auto_cycle": True,
        "speed": 1,
        "version": 0,
    }


def test_set_view_changes_only_what_it_is_given(boards: Any) -> None:
    """Each setting changes alone, and every call moves the version on."""
    display, _, weather = boards
    set_view(display, board=weather)
    set_view(display, auto_cycle=False)
    set_view(display, speed=2)
    display = Display.objects.get(pk=display.pk)
    assert (display.board, display.auto_cycle, display.speed) == (weather, False, 2)
    assert display.view_version == 3
    set_view(display)
    assert display.view_version == 4


def test_set_view_changes_the_state_version(boards: Any) -> None:
    """A TV polling with its ETag hears about a change of view."""
    display, _, weather = boards
    before = display.state()["version"]
    set_view(display, board=weather)
    assert Display.objects.get(pk=display.pk).state()["version"] != before


@pytest.mark.parametrize("speed", [-1, 3])
def test_set_view_refuses_a_speed_it_has_not_got(boards: Any, speed: int) -> None:
    """Speed is one of Slow, Normal and Fast."""
    with pytest.raises(ValueError, match="Slow, Normal, Fast"):
        set_view(boards[0], speed=speed)


def test_set_view_refuses_another_displays_board(boards: Any) -> None:
    """A board on someone else's display can't be shown on this one."""
    with pytest.raises(ValueError, match="another display"):
        set_view(boards[0], board=BoardFactory.create())


def test_a_post_turns_a_cycling_display_to_its_board(boards: Any) -> None:
    """While it cycles, the TV turns to a new post so it's seen."""
    display, _, weather = boards
    post_message(display, "Rain later", "Weather")
    assert Display.objects.get(pk=display.pk).board == weather


def test_a_post_leaves_a_held_board_alone(boards: Any) -> None:
    """With auto-cycle off, a post to another board doesn't move the TV."""
    display, home, _ = boards
    set_view(display, board=home, auto_cycle=False)
    post_message(display, "Rain later", "Weather")
    assert Display.objects.get(pk=display.pk).board == home


def test_clearing_a_board_leaves_the_display_where_it_is(boards: Any) -> None:
    """Only something new to read turns the TV."""
    display, home, _ = boards
    set_view(display, board=home)
    post_message(display, "", "Weather")
    assert Display.objects.get(pk=display.pk).board == home


def test_deleting_the_board_on_screen_turns_the_display_to_the_first(boards: Any) -> None:
    """The TV doesn't hold a board that's gone; it moves to the first, and hears so."""
    display, home, weather = boards
    set_view(display, board=weather)
    delete_board(weather)
    display = Display.objects.get(pk=display.pk)
    assert display.board is None
    assert display.shown_board() == home
    assert display.view_version == 2


def test_deleting_another_board_leaves_the_view_alone(boards: Any) -> None:
    """Only the board on screen going moves the view on."""
    display, home, weather = boards
    set_view(display, board=home)
    delete_board(weather)
    assert Display.objects.get(pk=display.pk).view_version == 1


def test_reload_counts_up_and_changes_the_version(boards: Any) -> None:
    """Each press of Reload is a new number, so the TV reloads once for it."""
    display = boards[0]
    before = display.state()
    reload(display)
    after = Display.objects.get(pk=display.pk).state()
    assert (before["reloads"], after["reloads"]) == (0, 1)
    assert after["version"] != before["version"]


def test_mark_seen_writes_only_every_few_seconds(boards: Any) -> None:
    """The TV polls every second; being seen is written down every few, not as a change."""
    display = boards[0]
    updated_at = display.updated_at
    mark_seen(display)
    first = Display.objects.get(pk=display.pk).seen_at
    assert first is not None
    mark_seen(display)
    assert Display.objects.get(pk=display.pk).seen_at == first
    display.seen_at = timezone.now() - timedelta(seconds=SEEN_EVERY_SECONDS + 1)
    mark_seen(display)
    later = Display.objects.get(pk=display.pk)
    assert later.seen_at is not None
    assert later.seen_at > first
    assert later.updated_at == updated_at


def test_state_names_each_board_by_uuid(boards: Any) -> None:
    """The TV reports a board by its uuid, so the state carries them."""
    display, home, weather = boards
    assert [b["uuid"] for b in display.state()["boards"]] == [str(home.uuid), str(weather.uuid)]


# The TV's views


def test_polling_marks_the_display_seen(client: Client, boards: Any) -> None:
    """The display page can say the TV is on because it polled."""
    display = boards[0]
    client.get(reverse("tv:state", args=[display.uuid]))
    assert Display.objects.get(pk=display.pk).seen_at is not None


def test_the_tv_reports_what_its_remote_did(boards: Any) -> None:
    """The TV's board, cycle, speed and sound are kept, with no CSRF token or sign-in."""
    display, _, weather = boards
    client = Client(enforce_csrf_checks=True)
    response = client.post(
        view_url(display),
        {"board": str(weather.uuid), "auto_cycle": False, "speed": 0, "sound": True},
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json() == {"version": 1}
    display = Display.objects.get(pk=display.pk)
    assert (display.board, display.auto_cycle, display.speed, display.sound) == (
        weather,
        False,
        0,
        True,
    )


def test_a_report_of_only_the_board_changes_only_the_board(client: Client, boards: Any) -> None:
    """Auto-cycle turning reports just the board."""
    display, _, weather = boards
    client.post(view_url(display), {"board": str(weather.uuid)}, content_type="application/json")
    display = Display.objects.get(pk=display.pk)
    assert (display.board, display.auto_cycle, display.speed, display.sound) == (
        weather,
        True,
        1,
        False,
    )


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "[1]",
        json.dumps({"board": "00000000-0000-4000-8000-000000000000"}),
        json.dumps({"speed": 9}),
        json.dumps({"speed": "fast"}),
        json.dumps({"speed": True}),
        json.dumps({"auto_cycle": "yes"}),
        json.dumps({"sound": 1}),
    ],
)
def test_a_report_it_cannot_use_is_refused(client: Client, boards: Any, body: str) -> None:
    """A bad report changes nothing, and the answer gives away nothing of why."""
    display = boards[0]
    response = client.post(view_url(display), body, content_type="application/json")
    assert response.status_code == 400
    assert response.json() == {"error": "That report can't be used."}
    assert Display.objects.get(pk=display.pk).view_version == 0


def test_a_report_for_an_unknown_display_is_404(client: Client) -> None:
    """A made-up uuid can't be written to."""
    url = reverse("tv:view", args=[uuid.uuid4()])
    assert client.post(url, {}, content_type="application/json").status_code == 404


def test_reports_are_posted(client: Client, boards: Any) -> None:
    """Reading the report address does nothing."""
    assert client.get(view_url(boards[0])).status_code == 405


def test_reports_are_rate_limited(client: Client, boards: Any) -> None:
    """A runaway TV, or someone with the link, can't write without end."""
    cache.clear()
    display = boards[0]
    for _ in range(VIEW_REPORTS_PER_MINUTE):
        response = client.post(view_url(display), {}, content_type="application/json")
        assert response.status_code == 200
    response = client.post(view_url(display), {}, content_type="application/json")
    assert response.status_code == 429


def test_the_tv_page_carries_what_it_needs_to_follow_and_report(
    client: Client, boards: Any
) -> None:
    """The TV starts at the display's speed, and knows where to report and when to reload."""
    display = boards[0]
    set_view(display, speed=2)
    content = client.get(reverse("tv:board", args=[display.uuid])).content.decode()
    assert f'data-view-url="{view_url(display)}"' in content
    assert 'data-speed="2"' in content
    assert 'data-reloads="0"' in content


# The display page's Remote


def test_the_remote_turns_the_display_to_a_board(signed_in: Client, boards: Any) -> None:
    """Showing a board keeps the page on the board being edited."""
    display, home, weather = boards
    response = signed_in.post(reverse("boards:show"), {"show": weather.uuid, "board": home.uuid})
    assert response["Location"] == f"{reverse('boards:manage')}?board={home.uuid}#remote"
    assert Display.objects.get(pk=display.pk).board == weather


def test_the_remote_shows_only_the_users_own_boards(signed_in: Client, boards: Any) -> None:
    """Someone else's board, or none, is refused."""
    for wanted in (BoardFactory.create().uuid, "", "nonsense"):
        assert signed_in.post(reverse("boards:show"), {"show": wanted}).status_code == 400
    assert Display.objects.get(pk=boards[0].pk).view_version == 0


def test_the_remote_turns_auto_cycle_off_and_on(signed_in: Client, boards: Any) -> None:
    """The switch posts the other value."""
    display = boards[0]
    signed_in.post(reverse("boards:auto_cycle"), {"auto_cycle": "off"})
    assert Display.objects.get(pk=display.pk).auto_cycle is False
    signed_in.post(reverse("boards:auto_cycle"), {"auto_cycle": "on"})
    assert Display.objects.get(pk=display.pk).auto_cycle is True
    signed_in.post(reverse("boards:auto_cycle"), {"auto_cycle": "maybe"})
    assert Display.objects.get(pk=display.pk).view_version == 2


def test_the_remote_sets_the_speed(signed_in: Client, boards: Any) -> None:
    """Slow, Normal or Fast; anything else is ignored."""
    display = boards[0]
    response = signed_in.post(reverse("boards:speed"), {"speed": "0"})
    assert response["Location"] == reverse("boards:manage") + "#remote"
    assert Display.objects.get(pk=display.pk).speed == 0
    signed_in.post(reverse("boards:speed"), {"speed": "7"})
    assert Display.objects.get(pk=display.pk).speed == 0


def test_the_remote_reloads_the_display(signed_in: Client, boards: Any) -> None:
    """Reload counts up, for the TV to see."""
    display = boards[0]
    signed_in.post(reverse("boards:reload"))
    assert Display.objects.get(pk=display.pk).reloads == 1


@pytest.mark.parametrize(
    "name", ["boards:show", "boards:auto_cycle", "boards:speed", "boards:reload"]
)
def test_remote_controls_send_a_signed_out_htmx_post_to_sign_in(client: Client, name: str) -> None:
    """A control pressed after the session ends loads sign-in, rather than emptying the card."""
    response = client.post(reverse(name), headers={"HX-Request": "true"})
    assert response.status_code == 204
    assert response["HX-Redirect"].startswith(reverse("accounts:sign_in"))


def test_the_remote_marks_what_the_display_shows(signed_in: Client, boards: Any) -> None:
    """The Remote's board, cycle and speed are the display's; the list marks its board."""
    display, home, weather = boards
    set_view(display, board=weather, auto_cycle=False, speed=0)
    content = signed_in.get(reverse("boards:manage")).content.decode()
    assert f'value="{weather.uuid}" aria-pressed="true"' in content
    assert f'value="{home.uuid}" aria-pressed="false"' in content
    assert 'name="speed" value="0" aria-pressed="true"' in content
    assert 'name="auto_cycle" value="on" role="switch" aria-checked="false"' in content
    assert f'data-on-display="{weather.uuid}">' in content
    assert f'data-on-display="{home.uuid}" hidden>' in content


def test_the_preview_says_when_its_board_is_not_on_the_display(
    signed_in: Client, boards: Any
) -> None:
    """Editing a board the TV isn't showing says so, rather than "On the display"."""
    display, home, weather = boards
    set_view(display, board=weather)
    content = signed_in.get(reverse("boards:manage"), {"board": home.uuid}).content.decode()
    assert "Not on the display</span>" in content
    assert 'data-not-shown="true"' in content
    content = signed_in.get(reverse("boards:manage"), {"board": weather.uuid}).content.decode()
    assert ">On the display</span>" in content


@pytest.mark.parametrize(
    ("seen", "says"),
    [
        (timedelta(seconds=2), "Living room is showing Home"),
        (timedelta(minutes=10), "Living room was last seen 10"),
        (None, "Open your display link on a screen to see it here"),
    ],
)
def test_the_remote_says_whether_the_display_is_on(
    signed_in: Client, boards: Any, seen: timedelta | None, says: str
) -> None:
    """Seen in the last few seconds, it's showing a board; otherwise when it was last seen."""
    display = boards[0]
    Display.objects.filter(pk=display.pk).update(seen_at=timezone.now() - seen if seen else None)
    content = signed_in.get(reverse("boards:manage")).content.decode()
    assert says in content
    assert ("status--live" in content.split("data-remote-status")[0].rsplit("<p", 1)[1]) == (
        seen is not None and seen.total_seconds() < 15
    )


def test_the_display_page_polls_its_own_state(signed_in: Client, boards: Any) -> None:
    """The page's state has when the TV was seen, and is never kept by a cache."""
    display = boards[0]
    mark_seen(display)
    response = signed_in.get(reverse("boards:state"))
    assert response["Cache-Control"] == "no-store"
    state = response.json()
    seen_at = Display.objects.get(pk=display.pk).seen_at
    assert seen_at is not None
    assert state["seen_at"] == seen_at.isoformat()
    assert state["view"]["board"] == str(boards[1].uuid)
    content = signed_in.get(reverse("boards:manage")).content.decode()
    assert f'data-state-url="{reverse("boards:state")}"' in content


def test_the_display_page_state_needs_sign_in(client: Client) -> None:
    """Signed out, it's a 401, not someone else's display."""
    assert client.get(reverse("boards:state")).status_code == 401


def test_the_display_page_state_is_the_users_own(client: Client, boards: Any) -> None:
    """Another account sees its own display."""
    other = UserFactory.create(username="other")
    client.force_login(other)
    names = [b["name"] for b in client.get(reverse("boards:state")).json()["boards"]]
    assert names == ["Home"]
