"""Webhook HMAC da GPU: progresso, falha e confirmação do objeto no storage."""

import hashlib
import hmac
import json
import time

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from apps.media_library.quotas import StorageQuotaExceededError

from .models import ItemProducao, LoteProducao
from .services import entregar_item


def _assinatura_valida(request, secret):
    timestamp = request.headers.get("X-Workflow-Timestamp", "")
    assinatura = request.headers.get("X-Workflow-Signature", "")
    try:
        if abs(int(time.time()) - int(timestamp)) > 300:
            return False
    except (TypeError, ValueError):
        return False
    esperada = hmac.new(secret.encode(), timestamp.encode() + b"." + request.body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={esperada}", assinatura)


@csrf_exempt
@ratelimit(key="ip", rate="1200/m", block=True)
@require_POST
def gpu_webhook(request, lote_id):
    try:
        lote = LoteProducao.objects.get(pk=lote_id)
    except (LoteProducao.DoesNotExist, ValueError):
        return JsonResponse({"erro": "Lote não encontrado."}, status=404)
    if len(request.body) > 64 * 1024:
        return JsonResponse({"erro": "Payload muito grande."}, status=413)
    if not _assinatura_valida(request, lote.webhook_secret):
        return JsonResponse({"erro": "Assinatura inválida ou expirada."}, status=403)
    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"erro": "JSON inválido."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"erro": "Objeto JSON esperado."}, status=400)

    try:
        item = ItemProducao.objects.select_related("lote__workspace", "upload", "media_asset").get(
            pk=payload.get("job_id"), lote=lote
        )
    except (ItemProducao.DoesNotExist, ValueError):
        return JsonResponse({"erro": "Job não encontrado neste lote."}, status=404)
    status = payload.get("status")
    if status not in ("queued", "rendering", "rendered", "completed", "failed"):
        return JsonResponse({"erro": "Status desconhecido."}, status=400)

    if status == "completed":
        try:
            asset = entregar_item(item, str(payload.get("storage_key") or ""))
        except FileNotFoundError as exc:
            return JsonResponse({"erro": str(exc)}, status=409)
        except ValueError as exc:
            return JsonResponse({"erro": str(exc)}, status=400)
        except StorageQuotaExceededError as exc:
            return JsonResponse({"erro": str(exc)}, status=413)
        except ValidationError as exc:
            return JsonResponse({"erro": exc.messages}, status=422)
        return JsonResponse({"ok": True, "status": "entregue", "media_asset_id": str(asset.id)})

    with transaction.atomic():
        item = ItemProducao.objects.select_for_update().get(pk=item.pk)
        if item.status in (ItemProducao.Status.ENTREGUE, ItemProducao.Status.FALHOU):
            return JsonResponse({"ok": True, "status": item.status})
        if item.status == ItemProducao.Status.RENDERIZADO and status in ("queued", "rendering"):
            return JsonResponse({"ok": True, "status": item.status})
        if item.status == ItemProducao.Status.RENDERIZANDO and status == "queued":
            return JsonResponse({"ok": True, "status": item.status})
        if status == "queued":
            item.status = ItemProducao.Status.AGUARDANDO
            item.progresso = 0
        elif status == "rendering":
            item.status = ItemProducao.Status.RENDERIZANDO
            progresso = payload.get("progress", 10)
            if type(progresso) is not int:
                return JsonResponse({"erro": "progress deve ser inteiro."}, status=400)
            item.progresso = max(0, min(progresso, 95))
            item.enviado_em = item.enviado_em or timezone.now()
        elif status == "rendered":
            item.status = ItemProducao.Status.RENDERIZADO
            item.progresso = 95
        else:
            item.status = ItemProducao.Status.FALHOU
            item.erro = str(payload.get("error") or "Falha informada pela GPU.")[:2000]
        item.save(update_fields=["status", "progresso", "erro", "enviado_em", "atualizado_em"])
        item.lote.atualizar_status()
    return JsonResponse({"ok": True, "status": item.status})
