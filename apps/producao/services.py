"""Criação do job_config.json, acionamento da GPU e entrega dos vídeos."""

import hashlib
import json
from datetime import timedelta

import httpx
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.media_library.models import PendingUpload
from apps.media_library.services import inspect_uploaded_object, register_uploaded_asset
from apps.media_library.storage import generate_storage_key, is_s3_backend, presign_upload
from apps.media_library.validators import MAX_FILE_SIZES

from .models import ItemProducao, LoteProducao


def configuracao_gpu_pronta():
    return bool(
        settings.GPU_API_URL
        and settings.GPU_API_TOKEN
        and settings.GPU_RENDER_COMMAND
        and settings.APP_URL
        and is_s3_backend()
    )


def callback_url(lote):
    return settings.APP_URL.rstrip("/") + reverse("producao_webhook", kwargs={"lote_id": lote.id})


def _novo_upload(item):
    lote = item.lote
    expira_em = timezone.now() + timedelta(seconds=settings.PRODUCAO_UPLOAD_URL_EXPIRE)
    pending = PendingUpload.objects.create(
        organization=lote.workspace.organization,
        workspace=lote.workspace,
        created_by=lote.criado_por,
        storage_key=generate_storage_key(f"{item.titulo[:180]}.mp4"),
        declared_content_type="video/mp4",
        declared_filename=f"{item.titulo[:230]}.mp4",
        max_bytes=MAX_FILE_SIZES["video"],
        expires_at=expira_em,
    )
    upload = presign_upload(
        pending.storage_key,
        content_type="video/mp4",
        max_bytes=pending.max_bytes,
        expires_in=settings.PRODUCAO_UPLOAD_URL_EXPIRE,
    )
    item.upload = pending
    item.status = ItemProducao.Status.AGUARDANDO
    item.progresso = 0
    item.erro = ""
    item.save(update_fields=["upload", "status", "progresso", "erro", "atualizado_em"])
    return upload


def gerar_job_config(lote):
    """Materializa um manifesto privado com URLs temporárias de download/upload."""
    if not is_s3_backend():
        raise RuntimeError("Configure STORAGE_BACKEND=s3: a GPU precisa de storage compartilhado.")
    if not settings.GPU_RENDER_COMMAND:
        raise RuntimeError("Configure GPU_RENDER_COMMAND com o renderer instalado na imagem da GPU.")

    videos = []
    for item in lote.itens.select_related("upload").order_by("linha"):
        if item.status == ItemProducao.Status.ENTREGUE:
            continue
        upload = _novo_upload(item)
        videos.append(
            {
                "job_id": str(item.id),
                "titulo": item.titulo,
                "roteiro": item.roteiro,
                "prompt_imagem": item.prompt_imagem,
                "storage_key": item.upload.storage_key,
                "upload": upload,
            }
        )
    if not videos:
        raise RuntimeError("Não há vídeos pendentes neste lote.")

    config = {
        "versao": 1,
        "lote_id": str(lote.id),
        "callback_url": callback_url(lote),
        "webhook_secret": lote.webhook_secret,
        "render_command": settings.GPU_RENDER_COMMAND,
        "shutdown_command": settings.GPU_SHUTDOWN_COMMAND,
        "perfil": {
            "id": str(lote.perfil_id),
            "plataforma": lote.perfil.platform,
            "nome": lote.perfil.account_name,
            "handle": lote.perfil.account_handle,
        },
        "parametros_ia": {"voz": lote.voz, "estilo": lote.estilo, "avatar": lote.avatar},
        "videos": videos,
    }
    conteudo = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()
    if lote.job_config:
        lote.job_config.delete(save=False)
    lote.job_config.save("job_config.json", ContentFile(conteudo), save=False)
    lote.job_config_sha256 = hashlib.sha256(conteudo).hexdigest()
    lote.status = LoteProducao.Status.LIGANDO_GPU
    lote.erro = ""
    lote.save(update_fields=["job_config", "job_config_sha256", "status", "erro", "atualizado_em"])
    return config


def _ligar_gpu(lote):
    resposta = httpx.post(
        settings.GPU_API_URL,
        headers={
            "Authorization": f"Bearer {settings.GPU_API_TOKEN}",
            "Idempotency-Key": str(lote.id),
        },
        json={
            "job_id": str(lote.id),
            "job_config_url": lote.job_config.url,
            "job_config_sha256": lote.job_config_sha256,
            "callback_url": callback_url(lote),
            "shutdown_after_upload": True,
        },
        timeout=settings.GPU_API_TIMEOUT,
    )
    if not 200 <= resposta.status_code < 300:
        raise RuntimeError(f"Provedora GPU respondeu HTTP {resposta.status_code}: {resposta.text[:500]}")
    try:
        payload = resposta.json()
    except ValueError:
        payload = {}
    return str(payload.get("instance_id") or payload.get("id") or "")


def executar_lote(lote_id):
    """Roda somente no worker do Dashboard; nunca renderiza vídeo localmente."""
    try:
        lote = LoteProducao.objects.select_related("perfil", "workspace", "criado_por").get(pk=lote_id)
    except LoteProducao.DoesNotExist:
        return
    try:
        lote.status = LoteProducao.Status.PREPARANDO
        lote.save(update_fields=["status", "atualizado_em"])
        gerar_job_config(lote)
        lote.gpu_instance_id = _ligar_gpu(lote)
        lote.status = LoteProducao.Status.PROCESSANDO
        lote.enviado_em = timezone.now()
        lote.save(update_fields=["gpu_instance_id", "status", "enviado_em", "atualizado_em"])
    except Exception as exc:
        lote.status = LoteProducao.Status.FALHOU
        lote.erro = str(exc)[:2000]
        lote.save(update_fields=["status", "erro", "atualizado_em"])
        lote.itens.exclude(status=ItemProducao.Status.ENTREGUE).update(
            status=ItemProducao.Status.FALHOU, progresso=0, erro=lote.erro
        )


def entregar_item(item, storage_key):
    """Valida o objeto remoto e registra uma única vez na Biblioteca de Mídia."""
    if item.media_asset_id:
        return item.media_asset
    if not item.upload or storage_key != item.upload.storage_key:
        raise ValueError("A chave do arquivo não corresponde ao upload presignado deste vídeo.")

    inspected = inspect_uploaded_object(item.upload)
    with transaction.atomic():
        item = ItemProducao.objects.select_for_update().select_related("lote__workspace").get(pk=item.pk)
        if item.media_asset_id:
            return item.media_asset
        pending = PendingUpload.objects.select_for_update().get(pk=item.upload_id)
        if pending.finalized_at and pending.media_asset_id:
            asset = pending.media_asset
        else:
            asset = register_uploaded_asset(
                pending=pending,
                inspected=inspected,
                uploaded_by=item.lote.criado_por,
                title=item.titulo,
                tags=["workflow-producao"],
            )
            pending.finalized_at = timezone.now()
            pending.media_asset = asset
            pending.save(update_fields=["finalized_at", "media_asset"])
        item.media_asset = asset
        item.status = ItemProducao.Status.ENTREGUE
        item.progresso = 100
        item.concluido_em = timezone.now()
        item.erro = ""
        item.save(update_fields=["media_asset", "status", "progresso", "concluido_em", "erro", "atualizado_em"])
        item.lote.atualizar_status()
        transaction.on_commit(lambda: _processar_asset(str(asset.id)))
        return asset


def _processar_asset(asset_id):
    from apps.media_library.tasks import process_media_asset

    process_media_asset(asset_id)
