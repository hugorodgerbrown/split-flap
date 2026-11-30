"""Admin for displays and boards."""

from django.contrib import admin

from apps.boards.models import Board, Display, GitHubFeed


class BoardInline(admin.TabularInline):
    """A display's boards, edited with it."""

    model = Board
    extra = 0
    fields = ("name", "position", "message", "posted_at")
    readonly_fields = ("posted_at",)


@admin.register(Display)
class DisplayAdmin(admin.ModelAdmin):
    """Displays, oldest first, with their boards."""

    list_display = ("to_string", "owner", "sound", "sound_delay_ms", "uuid", "created_at")
    list_select_related = ("owner",)
    readonly_fields = ("uuid",)
    inlines = [BoardInline]


@admin.register(GitHubFeed)
class GitHubFeedAdmin(admin.ModelAdmin):
    """Boards fed by GitHub: the repo and its last snapshot, never the token."""

    list_display = ("to_string", "repo", "received_at", "event_at")
    list_select_related = ("board",)
    fields = (
        "board",
        "repo",
        "prs",
        "event",
        "event_at",
        "event_taken_at",
        "taken_at",
        "received_at",
    )
    readonly_fields = fields
