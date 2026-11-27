"""Aplica o dicionário PT-BR nas respostas HTML, JSON e nos toasts (HX-Trigger)."""

import json
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.utils import timezone

from .tradutor import tradutor

logger = logging.getLogger(__name__)

# Caminhos que não passam pela tradução: admin do Django (já tem tradução própria),
# API pública/MCP (contrato para agentes, deve ficar estável), arquivos e webhooks.
IGNORAR = ("/admin/", "/api/", "/static/", "/media/", "/health/", "/webhooks/", "/.well-known/")


class FusoHorarioMiddleware:
    """Mostra datas e horas no fuso do avatar (ou da organização) em todas as telas.

    O servidor continua em UTC (``TIME_ZONE``), que é como os horários são
    gravados e como o código interpreta horários sem fuso vindos das APIs. Aqui
    só ativamos o fuso de *exibição* durante a requisição, depois que o
    RBACMiddleware descobriu qual avatar está aberto (por isso ``process_view``).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()

    def process_view(self, request, view_func, view_args, view_kwargs):
        ws = getattr(request, "workspace", None)
        org = getattr(request, "org", None)
        nome = (ws.effective_timezone if ws else None) or (org.default_timezone if org else None)
        if not nome:
            return None
        try:
            timezone.activate(ZoneInfo(nome))
        except (ZoneInfoNotFoundError, ValueError):
            logger.warning("fuso horário inválido: %s", nome)
        return None


class TraducaoMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not getattr(settings, "PTBR_ATIVO", True) or request.path.startswith(IGNORAR):
            return response
        try:
            self._traduz(response)
        except Exception:  # a tradução nunca pode derrubar a página
            logger.exception("ptbr: falha ao traduzir %s", request.path)
        return response

    def _traduz(self, response):
        t = tradutor()
        gatilho = response.get("HX-Trigger")
        if gatilho and gatilho.lstrip().startswith("{"):
            response["HX-Trigger"] = json.dumps(t.json(json.loads(gatilho)), ensure_ascii=True)

        if getattr(response, "streaming", False) or response.get("Content-Disposition", "").startswith("attachment"):
            return
        tipo = response.get("Content-Type", "")
        if "text/html" in tipo:
            charset = response.charset or "utf-8"
            texto = response.content.decode(charset, errors="replace")
            novo = t.html(texto)
            fim = novo.rfind("</body>")
            if fim != -1:
                from .views import versao

                tag = f'<script src="/ptbr/tradutor.js?v={versao()}" defer></script>'
                novo = novo[:fim] + tag + novo[fim:]
            if novo != texto:
                response.content = novo.encode(charset)
        elif "application/json" in tipo and response.content:
            dados = json.loads(response.content)
            novo = t.json(dados)
            if novo != dados:
                response.content = json.dumps(novo, ensure_ascii=False).encode("utf-8")
        else:
            return
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
