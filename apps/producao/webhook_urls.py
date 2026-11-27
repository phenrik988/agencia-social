from django.urls import path

from .webhooks import gpu_webhook

urlpatterns = [path("gpu/<uuid:lote_id>/", gpu_webhook, name="producao_webhook")]
