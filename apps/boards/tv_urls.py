"""URLs for the TV: the board itself, the state it polls and its reports back, at /d/<uuid>/."""

from django.urls import path

from apps.boards import views

app_name = "tv"

urlpatterns = [
    path("<uuid:display_uuid>/", views.tv, name="board"),
    path("<uuid:display_uuid>/state.json", views.tv_state, name="state"),
    path("<uuid:display_uuid>/view.json", views.tv_view, name="view"),
]
