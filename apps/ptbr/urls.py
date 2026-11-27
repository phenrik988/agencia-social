from django.urls import path

from . import views

app_name = "ptbr"

urlpatterns = [
    path("tradutor.js", views.script, name="script"),
]
