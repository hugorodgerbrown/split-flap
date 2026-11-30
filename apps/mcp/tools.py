"""The MCP tools. Each is a function of (user, arguments) returning JSON-able data.

Add a tool by writing a function and listing it in TOOLS with its JSON
Schema. Raise ToolError for a mistake the model should see and correct.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from apps.boards.models import SPEEDS, Display
from apps.boards.services import (
    BoardError,
    display_for,
    find_board,
    post_message,
    reload,
    replay,
    set_sound,
    set_view,
)
from apps.public.pages import page_as_markdown


class ToolError(Exception):
    """A problem with the call that the model can fix and retry."""


@dataclass(frozen=True)
class Tool:
    """One MCP tool: its name, description, input schema and implementation."""

    name: str
    description: str
    input_schema: dict[str, Any]
    func: Callable[[Any, dict[str, Any]], dict[str, Any]]
    read_only: bool = True
    # The result's "markdown" is the text content, so the caller gets the
    # document itself rather than JSON around it.
    markdown: bool = False
    # A ui:// resource in apps/mcp/resources.py that the client renders with
    # the result (an MCP App). The text content still goes to the model.
    ui: str | None = None

    def describe(self) -> dict[str, Any]:
        """Return the tool as tools/list lists it."""
        described: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {"readOnlyHint": self.read_only},
        }
        if self.ui:
            # "ui/resourceUri" is the spec's older flat key, kept until every
            # client reads the nested one.
            described["_meta"] = {"ui": {"resourceUri": self.ui}, "ui/resourceUri": self.ui}
        return described


def list_boards(user: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Return every board on the user's display, what each shows, and which is on screen."""
    display = display_for(user)
    shown = display.shown_board()
    return {
        "display": display.name,
        "showing": shown.name if shown else None,
        "boards": [b.as_json() for b in display.boards.all()],
    }


def _remote(display: Display) -> dict[str, Any]:
    """Return how the display is set: the board it shows, auto-cycle, speed and sound."""
    shown = display.shown_board()
    return {
        "display": display.name,
        "showing": shown.name if shown else None,
        "auto_cycle": display.auto_cycle,
        "speed": SPEEDS[display.speed].lower(),
        "sound": display.sound,
    }


def _flag(args: dict[str, Any], key: str) -> bool | None:
    """Return the tool's ``key`` argument if it's a true or false, None if left out."""
    value = args.get(key)
    if value is not None and not isinstance(value, bool):
        raise ToolError(f"{key} must be true or false.")
    return value


def control_display(user: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Work the user's display like its remote: board, auto-cycle, speed, sound, replay, reload."""
    display = display_for(user)
    auto_cycle, sound = _flag(args, "auto_cycle"), _flag(args, "sound")
    board = None
    if args.get("board") is not None:
        try:
            board = find_board(display, _board_name(args))
        except BoardError as error:
            raise ToolError(str(error)) from error
    speed = args.get("speed")
    names = [name.lower() for name in SPEEDS]
    if speed is not None and speed not in names:
        raise ToolError(f"speed must be one of: {', '.join(names)}.")
    if board is not None or auto_cycle is not None or speed is not None:
        set_view(
            display,
            board=board,
            auto_cycle=auto_cycle,
            speed=names.index(speed) if speed is not None else None,
        )
    if sound is not None:
        set_sound(display, sound)
    if _flag(args, "replay"):
        replay(display)
    if _flag(args, "reload"):
        reload(display)
    return _remote(display)


def _board_name(args: dict[str, Any]) -> str | None:
    """Return the board name a tool was given, if any."""
    name = args.get("board")
    if name is not None and not isinstance(name, str):
        raise ToolError("board must be a string.")
    return name


def get_board(user: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Return one board on the user's display."""
    try:
        board = find_board(display_for(user), _board_name(args))
    except BoardError as error:
        raise ToolError(str(error)) from error
    return board.as_json()


def post_board_message(user: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Show a message on one of the user's boards."""
    text = args.get("text", "")
    if not isinstance(text, str):
        raise ToolError("text must be a string.")
    try:
        board = post_message(display_for(user), text, _board_name(args))
    except BoardError as error:
        raise ToolError(str(error)) from error
    return board.as_json()


def privacy_policy(user: Any, args: dict[str, Any]) -> dict[str, str]:
    """Return the privacy notice: what is kept about the user, and why."""
    return page_as_markdown("privacy")


def terms_of_service(user: Any, args: dict[str, Any]) -> dict[str, str]:
    """Return the terms of service."""
    return page_as_markdown("terms")


def help_page(user: Any, args: dict[str, Any]) -> dict[str, str]:
    """Return the help: signing in, passkeys, installing, offline use."""
    return page_as_markdown("help")


NO_ARGUMENTS: dict[str, Any] = {"type": "object", "properties": {}}

TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            name="post_message",
            description=(
                "Show a message on the user's split-flap board, which they watch on their display. "
                "The board has 6 rows of 22 tiles and shows capital letters, digits and "
                "! @ # $ ( ) - + & = ; : ' \" % , . / ? °. Lowercase is shown as capitals; "
                "anything else is a blank tile. Words wrap and the message is centred; use a "
                "line break to start a new row. {r} {o} {y} {g} {b} {v} {w} are red, orange, "
                "yellow, green, blue, violet and white colour tiles. These emoji show as "
                "pictograms: ☀ ⛅ ☁ 🌧 ⛈ ❄ 🌙 ☂ 🚆 ✈ 🚗 🚲 🏠 ☕ 🎵 📰 ❤ ★ 😊 ✓ ✗ ↑ ↓ ← →. "
                "If the display is auto-cycling it turns to the board within a second or two; if "
                "it's holding another board (auto-cycle off) it stays there. The board shows the "
                "message until the next one; boards fetch nothing themselves. An empty text "
                "clears the board, which then shows its name."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "maxLength": 400},
                    "board": {
                        "type": "string",
                        "maxLength": 40,
                        "description": (
                            "The board's name, as list_boards gives it; case doesn't matter. "
                            "Leave it out for the first board."
                        ),
                    },
                },
                "required": ["text"],
            },
            func=post_board_message,
            read_only=False,
        ),
        Tool(
            name="control_display",
            description=(
                "Work the user's split-flap display like its remote: turn it to a board, turn "
                "auto-cycle on or off (off holds the board it shows, even when something is "
                "posted to another), set the flip speed, turn the flap sound on or off, replay "
                "the board (flip it again from blank) or reload the display's page. Give only "
                "what should change; the display follows within a second or two. Answers with "
                "how the display is set now."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "board": {
                        "type": "string",
                        "maxLength": 40,
                        "description": (
                            "The board to show, by name as list_boards gives it; "
                            "case doesn't matter."
                        ),
                    },
                    "auto_cycle": {
                        "type": "boolean",
                        "description": "Turn to the next board every 30 seconds.",
                    },
                    "speed": {"type": "string", "enum": [name.lower() for name in SPEEDS]},
                    "sound": {"type": "boolean"},
                    "replay": {"type": "boolean", "description": "Flip the board again."},
                    "reload": {
                        "type": "boolean",
                        "description": "Reload the display's page, as if just switched on.",
                    },
                },
            },
            func=control_display,
            read_only=False,
        ),
        Tool(
            name="get_board",
            description="What one board on the user's split-flap display is showing.",
            input_schema={
                "type": "object",
                "properties": {
                    "board": {
                        "type": "string",
                        "maxLength": 40,
                        "description": (
                            "The board's name, as list_boards gives it; case doesn't matter. "
                            "Leave it out for the first board."
                        ),
                    }
                },
            },
            func=get_board,
        ),
        Tool(
            name="list_boards",
            description=(
                "List the boards on the user's split-flap display, in the order the display shows "
                "them, with the message each shows, and which board is on screen (showing). The "
                "user names their boards; an empty message means the board shows its name."
            ),
            input_schema=NO_ARGUMENTS,
            func=list_boards,
        ),
        Tool(
            name="privacy_policy",
            description=(
                "The privacy notice: what is kept about the user, why, and for how long. "
                "Use it for any question about privacy or personal data."
            ),
            input_schema=NO_ARGUMENTS,
            func=privacy_policy,
            markdown=True,
        ),
        Tool(
            name="terms_of_service",
            description="The terms of service for using the app.",
            input_schema=NO_ARGUMENTS,
            func=terms_of_service,
            markdown=True,
        ),
        Tool(
            name="help",
            description=(
                "How to use the app: signing in, passkeys, installing it and using it offline."
            ),
            input_schema=NO_ARGUMENTS,
            func=help_page,
            markdown=True,
        ),
    ]
}
