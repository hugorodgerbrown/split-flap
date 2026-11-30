"""URLs for the signed-in display page, its Remote and its boards' pages, under /app/."""

from django.urls import path

from apps.boards import views

app_name = "boards"

urlpatterns = [
    path("display/", views.display_manage, name="manage"),
    path("display/sound/", views.display_sound, name="sound"),
    path("display/sound/timing/", views.display_sound_delay, name="sound_delay"),
    path("display/replay/", views.display_replay, name="replay"),
    path("display/reload/", views.display_reload, name="reload"),
    path("display/show/", views.display_show, name="show"),
    path("display/auto-cycle/", views.display_auto_cycle, name="auto_cycle"),
    path("display/speed/", views.display_speed, name="speed"),
    path("display/state.json", views.display_state, name="state"),
    path("display/boards/", views.board_add, name="add"),
    path("display/boards/<uuid:board_uuid>/", views.board_detail, name="board"),
    path("display/boards/<uuid:board_uuid>/message/", views.board_message, name="message"),
    path("display/boards/<uuid:board_uuid>/delete/", views.board_delete, name="delete"),
    path("display/boards/<uuid:board_uuid>/github/", views.board_github, name="github"),
    path(
        "display/boards/<uuid:board_uuid>/github/disconnect/",
        views.board_github_disconnect,
        name="github_disconnect",
    ),
]
