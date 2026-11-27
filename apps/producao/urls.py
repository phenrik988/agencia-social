from django.urls import path

from . import views

app_name = "producao"

urlpatterns = [
    path("", views.index, name="index"),
    path("novo/", views.criar, name="criar"),
    path("<uuid:lote_id>/", views.detalhe, name="detalhe"),
    path("<uuid:lote_id>/status/", views.status, name="status"),
    path("<uuid:lote_id>/enviar/", views.enviar, name="enviar"),
    path("<uuid:lote_id>/planilha/", views.baixar_planilha, name="baixar_planilha"),
]
