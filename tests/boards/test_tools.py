"""Tests for the boards' MCP tools."""

from typing import Any

import pytest

from apps.boards.models import Display
from apps.boards.services import display_for
from apps.mcp.tools import (
    TOOLS,
    ToolError,
    control_display,
    get_board,
    list_boards,
    post_board_message,
)
from tests.factories import BoardFactory

pytestmark = pytest.mark.django_db


def test_post_then_get_and_list(user: Any) -> None:
    """post_message writes to the first board; get_board and list_boards read it back."""
    posted = post_board_message(user, {"text": "Hello from Claude"})
    assert posted["name"] == "Home"
    assert get_board(user, {})["message"] == "Hello from Claude"
    listed = list_boards(user, {})
    assert listed["display"] == display_for(user).name
    assert [b["name"] for b in listed["boards"]] == ["Home"]
    assert listed["showing"] == "Home"


def test_post_to_a_board_by_name(user: Any) -> None:
    """The board argument picks the board by name, in any case."""
    BoardFactory.create(display=display_for(user), name="Weather", position=1)
    post_board_message(user, {"text": "Rain later", "board": "weather"})
    assert get_board(user, {"board": "WEATHER"})["message"] == "Rain later"
    assert get_board(user, {})["message"] == ""


def test_boards_are_not_a_fixed_list() -> None:
    """The tools take any board name rather than an enum of kinds."""
    for name in ("post_message", "get_board"):
        board = TOOLS[name].input_schema["properties"]["board"]
        assert board["type"] == "string"
        assert "enum" not in board


@pytest.mark.parametrize(
    "args",
    [
        {"text": "x", "board": "Sports"},
        {"text": "x", "board": 3},
        {"text": 5},
        {"text": "x" * 401},
    ],
)
def test_post_errors_are_tool_errors(user: Any, args: dict[str, Any]) -> None:
    """Mistakes come back as ToolError so the model can correct them."""
    with pytest.raises(ToolError):
        post_board_message(user, args)


def test_get_unknown_board_names_the_boards(user: Any) -> None:
    """Asking for a board that doesn't exist says which boards there are."""
    with pytest.raises(ToolError, match="Home"):
        get_board(user, {"board": "Sports"})


def test_users_only_reach_their_own_boards(user: Any) -> None:
    """A board on someone else's display can't be read or written by name."""
    theirs = BoardFactory.create(name="Secret")
    with pytest.raises(ToolError):
        post_board_message(user, {"text": "hi", "board": "Secret"})
    theirs.refresh_from_db()
    assert theirs.message == ""


def test_control_display_works_it_like_its_remote(user: Any) -> None:
    """Board, auto-cycle, speed and sound in one call, answered with how it's set now."""
    BoardFactory.create(display=display_for(user), name="GitHub", position=1)
    result = control_display(
        user, {"board": "github", "auto_cycle": False, "speed": "fast", "sound": True}
    )
    assert result == {
        "display": "Living room",
        "showing": "GitHub",
        "auto_cycle": False,
        "speed": "fast",
        "sound": True,
    }
    assert list_boards(user, {})["showing"] == "GitHub"


def test_control_display_changes_only_what_it_is_given(user: Any) -> None:
    """With nothing to change it only reports; replay and reload count up."""
    display = display_for(user)
    assert control_display(user, {})["speed"] == "normal"
    assert Display.objects.get(pk=display.pk).view_version == 0
    control_display(user, {"replay": True, "reload": True})
    display = Display.objects.get(pk=display.pk)
    assert (display.replays, display.reloads, display.view_version) == (1, 1, 0)


@pytest.mark.parametrize(
    ("args", "error"),
    [
        ({"board": "Nope"}, "no board called"),
        ({"speed": "warp"}, "slow, normal, fast"),
        ({"auto_cycle": "yes"}, "auto_cycle must be true or false"),
        ({"reload": 1}, "reload must be true or false"),
    ],
)
def test_control_display_errors_are_tool_errors(
    user: Any, args: dict[str, Any], error: str
) -> None:
    """A mistake is worded for the model to fix."""
    with pytest.raises(ToolError, match=error):
        control_display(user, args)


def test_control_display_is_a_write() -> None:
    """Clients ask before letting a model work the display."""
    assert TOOLS["control_display"].describe()["annotations"] == {"readOnlyHint": False}
