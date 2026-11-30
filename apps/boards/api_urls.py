"""URLs for the endpoints that post to boards from outside, under /api/."""

from django.urls import path

from apps.boards import api

app_name = "api"

urlpatterns = [
    path("boards/<uuid:board_uuid>/github", api.github_snapshot, name="github"),
]
