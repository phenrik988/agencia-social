from django.urls import path

from . import views

app_name = "avatares"

urlpatterns = [
    path("", views.hub, name="hub"),
    path("novo/", views.criar, name="criar"),
]
