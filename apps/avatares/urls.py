from django.urls import path

from . import views, views_avatar

app_name = "avatares"

urlpatterns = [
    path("", views.hub, name="hub"),
    path("novo/", views.criar, name="criar"),
    path("<uuid:workspace_id>/links/", views_avatar.links, name="links"),
    path("<uuid:workspace_id>/links/novo/", views_avatar.link_salvar, name="link_criar"),
    path("<uuid:workspace_id>/links/<uuid:link_id>/", views_avatar.link_salvar, name="link_salvar"),
    path("<uuid:workspace_id>/links/<uuid:link_id>/apagar/", views_avatar.link_apagar, name="link_apagar"),
    path("<uuid:workspace_id>/saude/", views_avatar.saude, name="saude"),
    path("<uuid:workspace_id>/saude/salvar/", views_avatar.saude_salvar, name="saude_salvar"),
    path("<uuid:workspace_id>/saude/testar-proxy/", views_avatar.proxy_testar, name="proxy_testar"),
]
