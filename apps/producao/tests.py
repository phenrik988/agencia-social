import hashlib
import hmac
import json
import shlex
import sys
import time
from datetime import timedelta
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.media_library.models import PendingUpload
from apps.members.models import WorkspaceMembership
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace

from . import gpu_worker
from .forms import ler_planilha
from .models import ItemProducao, LoteProducao
from .services import executar_lote


def _perfil(organization, user, papel=WorkspaceMembership.WorkspaceRole.OWNER):
    avatar = Workspace.objects.create(organization=organization, name="Ana Fitness")
    WorkspaceMembership.objects.create(user=user, workspace=avatar, workspace_role=papel)
    return SocialAccount.objects.create(
        workspace=avatar,
        platform="instagram",
        account_platform_id="ig-ana",
        account_name="Ana Fitness",
        account_handle="ana.fit",
    )


def _lote(perfil, user):
    return LoteProducao.objects.create(
        workspace=perfil.workspace,
        perfil=perfil,
        planilha=SimpleUploadedFile("roteiros.csv", b"titulo;roteiro\nUm;Texto\n"),
        nome_planilha="roteiros.csv",
        voz="pt-BR-FranciscaNeural",
        estilo="UGC natural",
        avatar="avatar-01",
        prompt_imagem="Vertical 9:16",
        criado_por=user,
    )


def _post_webhook(client, lote, payload, secret=None):
    corpo = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    assinatura = hmac.new(
        (secret or lote.webhook_secret).encode(), timestamp.encode() + b"." + corpo, hashlib.sha256
    ).hexdigest()
    return client.post(
        reverse("producao_webhook", kwargs={"lote_id": lote.id}),
        data=corpo,
        content_type="application/json",
        HTTP_X_WORKFLOW_TIMESTAMP=timestamp,
        HTTP_X_WORKFLOW_SIGNATURE=f"sha256={assinatura}",
    )


@pytest.mark.django_db
def test_upload_csv_cria_lote_com_parametros_e_prompts(client, organization, org_owner, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    perfil = _perfil(organization, org_owner)
    client.force_login(org_owner)
    arquivo = SimpleUploadedFile(
        "roteiros.csv",
        b"titulo;roteiro;prompt_imagem\nAbertura;Primeiro texto;Cozinha clara\nFecho;Segundo texto;Fundo verde\n",
        content_type="text/csv",
    )
    resposta = client.post(
        reverse("producao:criar", kwargs={"workspace_id": perfil.workspace_id}),
        {
            "perfil": str(perfil.id),
            "planilha": arquivo,
            "voz": "voz-01",
            "estilo": "UGC",
            "avatar": "avatar-02",
            "prompt_imagem": "Vertical 9:16",
        },
    )
    assert resposta.status_code == 302
    lote = LoteProducao.objects.get()
    assert lote.voz == "voz-01" and lote.avatar == "avatar-02"
    itens = list(lote.itens.all())
    assert [item.roteiro for item in itens] == ["Primeiro texto", "Segundo texto"]
    assert itens[0].prompt_imagem == "Vertical 9:16\n\nCozinha clara"
    assert itens[1].prompt_imagem == "Vertical 9:16\n\nFundo verde"
    detalhe = client.get(reverse("producao:detalhe", kwargs={"workspace_id": perfil.workspace_id, "lote_id": lote.id}))
    html = detalhe.content.decode()
    assert detalhe.status_code == 200
    assert "data-workflow-canvas" in html and "data-drawer" in html
    assert html.count("data-node data-stage=") == 5
    assert "workflow_canvas.js" in html
    assert "workflow-nodes-v3-" in html
    assert "outfit-regular.ttf" in html and "outfit-semibold.ttf" in html
    assert '<main class="workflow-main' in html
    assert 'class="workflow-content' in html
    assert 'data-panel="5"' in html and "data-item-id=" in html
    inicio = client.get(reverse("producao:index", kwargs={"workspace_id": perfil.workspace_id}))
    assert "data-jobs-panel" in inicio.content.decode()
    assert "workflow-recent" not in inicio.content.decode()
    status = client.get(reverse("producao:status", kwargs={"workspace_id": perfil.workspace_id, "lote_id": lote.id}))
    assert status.status_code == 200
    assert len(status.json()["etapas"]) == 5
    assert status.json()["itens"][0]["progresso"] == 0
    assert all(
        nome in html
        for nome in ("Input de Dados", "Preparação de Ativos", "Comando de Render", "Processamento GPU", "Entrega")
    )


@pytest.mark.django_db
def test_xlsx_e_planilha_invalida(client, organization, org_owner):
    from io import BytesIO

    from openpyxl import Workbook

    workbook = Workbook()
    aba = workbook.active
    aba.append(["Título", "Roteiro", "Prompt_Imagem"])
    aba.append(["Teste", "Texto do vídeo", "Luz natural"])
    conteudo = BytesIO()
    workbook.save(conteudo)
    arquivo = SimpleUploadedFile("roteiros.xlsx", conteudo.getvalue())
    assert ler_planilha(arquivo) == [
        {"linha": 2, "titulo": "Teste", "roteiro": "Texto do vídeo", "prompt_imagem": "Luz natural"}
    ]

    perfil = _perfil(organization, org_owner)
    client.force_login(org_owner)
    resposta = client.post(
        reverse("producao:criar", kwargs={"workspace_id": perfil.workspace_id}),
        {
            "perfil": str(perfil.id),
            "planilha": SimpleUploadedFile("invalido.csv", b"titulo;texto\nSem coluna certa;abc"),
            "voz": "voz",
            "estilo": "estilo",
            "avatar": "avatar",
            "prompt_imagem": "",
        },
    )
    assert resposta.status_code == 400
    assert not LoteProducao.objects.exists()


@pytest.mark.django_db
def test_job_config_no_storage_e_api_liga_gpu_com_idempotencia(organization, org_owner, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.GPU_API_URL = "https://gpu.example.com/instances"
    settings.GPU_API_TOKEN = "token-secreto"
    settings.GPU_RENDER_COMMAND = "python /opt/render.py --job {job} --output {output}"
    settings.GPU_SHUTDOWN_COMMAND = "shutdown -h now"
    perfil = _perfil(organization, org_owner)
    lote = _lote(perfil, org_owner)
    ItemProducao.objects.create(lote=lote, linha=2, titulo="Um", roteiro="Texto", prompt_imagem="Vertical")

    with (
        mock.patch("apps.producao.services.is_s3_backend", return_value=True),
        mock.patch("apps.producao.services.generate_storage_key", return_value="media_library/2026/video.mp4"),
        mock.patch(
            "apps.producao.services.presign_upload",
            return_value={"method": "POST", "url": "https://s3.example.com", "fields": {"key": "video"}},
        ),
        mock.patch("apps.producao.services.httpx.post") as post,
    ):
        post.return_value = mock.Mock(status_code=202, json=lambda: {"instance_id": "gpu-01"}, text="")
        executar_lote(lote.id)

    lote.refresh_from_db()
    item = lote.itens.get()
    assert lote.status == LoteProducao.Status.PROCESSANDO and lote.gpu_instance_id == "gpu-01"
    assert lote.enviado_em and item.status == ItemProducao.Status.AGUARDANDO
    with lote.job_config.open("r") as arquivo:
        config = json.load(arquivo)
    assert config["lote_id"] == str(lote.id)
    assert config["parametros_ia"] == {"voz": lote.voz, "estilo": lote.estilo, "avatar": lote.avatar}
    assert config["videos"][0]["job_id"] == str(item.id)
    assert config["videos"][0]["storage_key"] == item.upload.storage_key
    assert config["shutdown_command"] == "shutdown -h now"
    assert "token-secreto" not in json.dumps(config)
    assert post.call_args.kwargs["headers"]["Idempotency-Key"] == str(lote.id)
    assert post.call_args.kwargs["json"]["shutdown_after_upload"] is True


@pytest.mark.django_db
def test_webhook_atualiza_progresso_confirma_storage_e_libera_midia(client, organization, org_owner, settings):
    settings.GPU_RENDER_COMMAND = "renderer {job} {output}"
    perfil = _perfil(organization, org_owner)
    lote = _lote(perfil, org_owner)
    lote.status = LoteProducao.Status.PROCESSANDO
    lote.save()
    pending = PendingUpload.objects.create(
        organization=organization,
        workspace=perfil.workspace,
        created_by=org_owner,
        storage_key="media_library/2026/final.mp4",
        declared_content_type="video/mp4",
        declared_filename="final.mp4",
        max_bytes=1024**3,
        expires_at=timezone.now() + timedelta(hours=6),
    )
    item = ItemProducao.objects.create(
        lote=lote, linha=2, titulo="Um", roteiro="Texto", upload=pending, status=ItemProducao.Status.AGUARDANDO
    )
    resposta = _post_webhook(client, lote, {"job_id": str(item.id), "status": "rendering", "progress": 45})
    assert resposta.status_code == 200
    item.refresh_from_db()
    assert item.status == ItemProducao.Status.RENDERIZANDO and item.progresso == 45

    # Uma mensagem antiga não pode regredir um vídeo já renderizado.
    _post_webhook(client, lote, {"job_id": str(item.id), "status": "rendered"})
    _post_webhook(client, lote, {"job_id": str(item.id), "status": "queued"})
    item.refresh_from_db()
    assert item.status == ItemProducao.Status.RENDERIZADO

    with (
        mock.patch(
            "apps.producao.services.inspect_uploaded_object",
            return_value={"size": 1234, "media_type": "video", "mime": "video/mp4"},
        ) as inspecao,
        mock.patch("apps.producao.services._processar_asset"),
    ):
        concluido = _post_webhook(
            client,
            lote,
            {"job_id": str(item.id), "status": "completed", "storage_key": pending.storage_key, "size": 1234},
        )
    assert concluido.status_code == 200
    item.refresh_from_db()
    lote.refresh_from_db()
    pending.refresh_from_db()
    assert item.status == ItemProducao.Status.ENTREGUE and item.progresso == 100
    assert item.media_asset.file.name == pending.storage_key
    assert item.media_asset.workspace == perfil.workspace
    assert pending.finalized_at and pending.media_asset == item.media_asset
    assert lote.status == LoteProducao.Status.CONCLUIDO
    inspecao.assert_called_once()
    assert concluido.json()["media_asset_id"] == str(item.media_asset_id)


@pytest.mark.django_db
def test_webhook_rejeita_assinatura_invalida(client, organization, org_owner):
    perfil = _perfil(organization, org_owner)
    lote = _lote(perfil, org_owner)
    item = ItemProducao.objects.create(lote=lote, linha=2, titulo="Um", roteiro="Texto")
    invalida = _post_webhook(client, lote, {"job_id": str(item.id), "status": "rendering"}, secret="errado")
    assert invalida.status_code == 403
    item.refresh_from_db()
    assert item.status == ItemProducao.Status.PENDENTE


@pytest.mark.django_db
def test_viewer_nao_cria_nem_liga_gpu(client, organization, org_owner, django_user_model):
    perfil = _perfil(organization, org_owner)
    lote = _lote(perfil, org_owner)
    leitor = django_user_model.objects.create_user(
        email="viewer-producao@example.com", password="x", tos_accepted_at=timezone.now()
    )
    WorkspaceMembership.objects.create(
        user=leitor, workspace=perfil.workspace, workspace_role=WorkspaceMembership.WorkspaceRole.VIEWER
    )
    client.force_login(leitor)
    assert client.post(reverse("producao:criar", kwargs={"workspace_id": perfil.workspace_id}), {}).status_code == 403
    assert (
        client.post(
            reverse("producao:enviar", kwargs={"workspace_id": perfil.workspace_id, "lote_id": lote.id})
        ).status_code
        == 403
    )
    lote.refresh_from_db()
    assert lote.status == LoteProducao.Status.RASCUNHO


def test_worker_executa_renderer_e_desliga_apos_falha(tmp_path):
    renderer = tmp_path / "renderer.py"
    renderer.write_text(
        "import argparse, pathlib; p=argparse.ArgumentParser(); p.add_argument('--job'); "
        "p.add_argument('--output'); a=p.parse_args(); pathlib.Path(a.output).write_bytes(b'mp4')",
        encoding="utf-8",
    )
    video = {"job_id": "job-1", "titulo": "Um", "roteiro": "Texto"}
    caminho, tamanho = gpu_worker.renderizar(
        video,
        {"voz": "voz"},
        f"{shlex.quote(sys.executable)} {shlex.quote(str(renderer))} --job {{job}} --output {{output}}",
        tmp_path,
    )
    assert caminho.read_bytes() == b"mp4" and tamanho == 3

    with (
        mock.patch.object(gpu_worker, "baixar_config", side_effect=RuntimeError("boot falhou")),
        mock.patch.object(gpu_worker, "desligar") as desligar,
        mock.patch.object(sys, "argv", ["gpu_worker.py", "--config-url", "https://config"]),
        pytest.raises(RuntimeError),
    ):
        gpu_worker.main()
    desligar.assert_called_once_with("shutdown -h now")
