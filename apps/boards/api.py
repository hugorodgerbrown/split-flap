"""The endpoint a repo's GitHub Action posts its pull requests to.

``POST /api/boards/<board uuid>/github`` with ``Authorization: Bearer <token>``
and a snapshot (apps/boards/github.py). The Action sends no cookies, so
there is no session for a forged request to ride on and the endpoint is
exempt from CSRF; the token is what authenticates it.
"""

from __future__ import annotations

import json
import logging
from uuid import UUID

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.boards.github import (
    PROBLEMS,
    SnapshotError,
    clean_snapshot,
    receive,
    token_matches,
    view,
)
from apps.boards.models import GitHubFeed
from apps.core.ratelimit import client_ip, over_limit

logger = logging.getLogger(__name__)

# The largest snapshot taken: a hundred PRs with long titles is well under this.
MAX_BODY_BYTES = 128 * 1024
# Snapshots a board takes a minute: a busy repo's Action posts a few.
SNAPSHOTS_PER_MINUTE = 30
# Requests one address may make a minute, with or without a token.
ATTEMPTS_PER_MINUTE = 120


def _json(data: dict[str, object], status: int = 200) -> JsonResponse:
    """Return ``data`` as JSON that nothing on the way may keep."""
    response = JsonResponse(data, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _bearer(request: HttpRequest) -> str:
    """Return the request's bearer token, or an empty string."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


# The Action sends no cookies (see the module docstring).
@csrf_exempt  # nosemgrep: python.django.security.audit.csrf-exempt.no-csrf-exempt
@require_POST
def github_snapshot(request: HttpRequest, board_uuid: UUID) -> HttpResponse:
    """Take a snapshot of a repo's open pull requests for the board it feeds."""
    # Guessing tokens is limited by address; a board's own quota counts only
    # posts with its token, so nobody without it can use the quota up.
    if over_limit(
        "github-snapshot-ip", client_ip(request), limit=ATTEMPTS_PER_MINUTE, window_seconds=60
    ):
        return _json({"error": "Too many requests: try again in a minute."}, status=429)
    token = _bearer(request)
    feed = GitHubFeed.objects.select_related("board").filter(board__uuid=board_uuid).first()
    # An unknown board and a wrong token look the same, so neither can be probed for.
    if feed is None or not token or not token_matches(feed, token):
        response = _json({"error": "Missing or wrong token."}, status=401)
        response["WWW-Authenticate"] = "Bearer"
        return response
    if over_limit(
        "github-snapshot", str(board_uuid), limit=SNAPSHOTS_PER_MINUTE, window_seconds=60
    ):
        return _json({"error": "Too many snapshots: try again in a minute."}, status=429)
    if len(request.body) > MAX_BODY_BYTES:
        return _json({"error": "That snapshot is too large."}, status=413)
    try:
        data = json.loads(request.body or b"null")
    except ValueError:  # UnicodeDecodeError is a ValueError
        return _json({"error": "Send valid JSON."}, status=400)
    try:
        snapshot = clean_snapshot(data)
    except SnapshotError as error:
        return _json({"error": PROBLEMS.get(error.problem, "Send a valid snapshot.")}, status=400)
    applied = receive(feed, snapshot)
    feed.refresh_from_db()
    logger.info("GitHub snapshot for board %s: %d PRs", feed.board_id, len(feed.prs))
    return _json({"applied": applied, "shows": view(feed.board).message})
