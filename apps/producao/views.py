"""Telas do orquestrador; nenhuma renderização acontece nestas views."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from apps.members.decorators import require_workspace_role

from .forms import LoteProducaoForm
from .models import ItemProducao, LoteProducao
from .services import configuracao_gpu_pronta
from .tasks import executar_lote_task


def _etapas(lote, itens):
    estados = [item.status for item in itens]
    entregues = estados.count(ItemProducao.Status.ENTREGUE)
    renderizados = estados.count(ItemProducao.Status.RENDERIZADO)
    falhas = estados.count(ItemProducao.Status.FALHOU)

    etapa2 = "concluido" if lote.job_config else "pendente"
    if lote.status == LoteProducao.Status.PREPARANDO:
        etapa2 = "processando"
    elif lote.status == LoteProducao.Status.FALHOU and not lote.job_config:
        etapa2 = "erro"
    etapa3 = "concluido" if lote.enviado_em else "pendente"
    if lote.status == LoteProducao.Status.LIGANDO_GPU:
        etapa3 = "processando"
    elif lote.status == LoteProducao.Status.FALHOU and lote.job_config:
        etapa3 = "erro"

    if estados and all(estado in (ItemProducao.Status.RENDERIZADO, ItemProducao.Status.ENTREGUE) for estado in estados):
        etapa4 = "concluido"
    elif any(
        estado in (ItemProducao.Status.RENDERIZANDO, ItemProducao.Status.RENDERIZADO, ItemProducao.Status.ENTREGUE)
        for estado in estados
    ):
        etapa4 = "processando"
    elif falhas:
        etapa4 = "erro"
    else:
        etapa4 = "pendente"

    if estados and entregues == len(estados):
        etapa5 = "concluido"
    elif renderizados or entregues:
        etapa5 = "processando"
    elif falhas and lote.status in (LoteProducao.Status.FALHOU, LoteProducao.Status.CONCLUIDO_COM_ERROS):
        etapa5 = "erro"
    else:
        etapa5 = "pendente"

    return [
        {"numero": 1, "titulo": "Input de Dados", "detalhe": f"{len(itens)} roteiros validados", "estado": "concluido"},
        {"numero": 2, "titulo": "Preparação de Ativos", "detalhe": f"{lote.avatar} · {lote.voz}", "estado": etapa2},
        {
            "numero": 3,
            "titulo": "Comando de Render",
            "detalhe": lote.gpu_instance_id or "Sinal para ligar a GPU",
            "estado": etapa3,
        },
        {
            "numero": 4,
            "titulo": "Processamento GPU",
            "detalhe": f"{renderizados + entregues}/{len(itens)} renderizados",
            "estado": etapa4,
        },
        {"numero": 5, "titulo": "Entrega", "detalhe": f"{entregues}/{len(itens)} disponíveis", "estado": etapa5},
    ]


def _contexto_detalhe(lote):
    itens = list(lote.itens.select_related("media_asset", "upload"))
    progresso = round(sum(item.progresso for item in itens) / len(itens)) if itens else 0
    return {
        "lote": lote,
        "itens": itens,
        "etapas": _etapas(lote, itens),
        "progresso": progresso,
        "gpu_pronta": configuracao_gpu_pronta(),
    }


def _etapas_novo():
    return [
        {"numero": 1, "titulo": "Input de Dados", "detalhe": "Planilha e perfil", "estado": "pendente"},
        {
            "numero": 2,
            "titulo": "Preparação de Ativos",
            "detalhe": "Avatar, voz, estilo e prompts",
            "estado": "pendente",
        },
        {"numero": 3, "titulo": "Comando de Render", "detalhe": "Revisar e criar o lote", "estado": "pendente"},
        {"numero": 4, "titulo": "Processamento GPU", "detalhe": "Disponível após criar o lote", "estado": "pendente"},
        {"numero": 5, "titulo": "Entrega", "detalhe": "Storage e Biblioteca", "estado": "pendente"},
    ]


@login_required
def index(request, workspace_id):
    lotes = (
        LoteProducao.objects.filter(workspace=request.workspace)
        .select_related("perfil")
        .annotate(
            total=Count("itens"),
            entregues=Count("itens", filter=Q(itens__status=ItemProducao.Status.ENTREGUE)),
        )
    )
    return render(
        request,
        "producao/index.html",
        {
            "lotes": lotes,
            "etapas": _etapas_novo(),
            "form": LoteProducaoForm(workspace=request.workspace),
            "gpu_pronta": configuracao_gpu_pronta(),
        },
    )


@login_required
@require_POST
@require_workspace_role("editor")
def criar(request, workspace_id):
    form = LoteProducaoForm(request.POST, request.FILES, workspace=request.workspace)
    if not form.is_valid():
        lotes = LoteProducao.objects.filter(workspace=request.workspace).select_related("perfil")
        return render(
            request,
            "producao/index.html",
            {"lotes": lotes, "etapas": _etapas_novo(), "form": form, "gpu_pronta": configuracao_gpu_pronta()},
            status=400,
        )
    with transaction.atomic():
        lote = form.save(commit=False)
        lote.workspace = request.workspace
        lote.nome_planilha = form.cleaned_data["planilha"].name
        lote.criado_por = request.user
        lote.save()
        ItemProducao.objects.bulk_create(
            [
                ItemProducao(
                    lote=lote,
                    linha=linha["linha"],
                    titulo=linha["titulo"],
                    roteiro=linha["roteiro"],
                    prompt_imagem="\n\n".join(
                        parte for parte in (lote.prompt_imagem, linha.get("prompt_imagem", "")) if parte
                    ),
                )
                for linha in form.roteiros
            ]
        )
    messages.success(request, f"{len(form.roteiros)} roteiros validados. Revise os ativos e gere o job da GPU.")
    return redirect("producao:detalhe", workspace_id=request.workspace.id, lote_id=lote.id)


@login_required
def detalhe(request, workspace_id, lote_id):
    lote = get_object_or_404(LoteProducao, pk=lote_id, workspace=request.workspace)
    return render(request, "producao/detalhe.html", _contexto_detalhe(lote))


@login_required
@require_GET
def status(request, workspace_id, lote_id):
    lote = get_object_or_404(LoteProducao, pk=lote_id, workspace=request.workspace)
    contexto = _contexto_detalhe(lote)
    itens = []
    for item in contexto["itens"]:
        if item.media_asset_id:
            argumentos = {"workspace_id": request.workspace.id, "asset_id": item.media_asset_id}
            download = reverse("media_library:asset_download", kwargs=argumentos)
            biblioteca = reverse("media_library:asset_detail", kwargs=argumentos)
        else:
            download = biblioteca = ""
        itens.append(
            {
                "id": str(item.id),
                "status": item.status,
                "status_label": item.get_status_display(),
                "progresso": item.progresso,
                "erro": item.erro,
                "download_url": download,
                "biblioteca_url": biblioteca,
            }
        )
    return JsonResponse(
        {
            "status": lote.status,
            "status_label": lote.get_status_display(),
            "erro": lote.erro,
            "gpu_instance_id": lote.gpu_instance_id,
            "progresso": contexto["progresso"],
            "etapas": contexto["etapas"],
            "itens": itens,
        }
    )


@login_required
@require_POST
@require_workspace_role("editor")
def enviar(request, workspace_id, lote_id):
    lote = get_object_or_404(LoteProducao, pk=lote_id, workspace=request.workspace)
    if lote.status != LoteProducao.Status.RASCUNHO:
        messages.error(request, "Este lote já foi enviado. Para evitar custo duplicado, crie outro lote.")
        return redirect("producao:detalhe", workspace_id=request.workspace.id, lote_id=lote.id)
    if not configuracao_gpu_pronta():
        messages.error(request, "Configure S3, GPU_API_URL, GPU_API_TOKEN e GPU_RENDER_COMMAND antes de ligar a GPU.")
        return redirect("producao:detalhe", workspace_id=request.workspace.id, lote_id=lote.id)
    atualizado = LoteProducao.objects.filter(pk=lote.id, status=LoteProducao.Status.RASCUNHO).update(
        status=LoteProducao.Status.PREPARANDO
    )
    if atualizado:
        transaction.on_commit(lambda: executar_lote_task(str(lote.id)))
        messages.success(request, "Job enfileirado. O Dashboard gerará o JSON e enviará o sinal para a GPU.")
    return redirect("producao:detalhe", workspace_id=request.workspace.id, lote_id=lote.id)


@login_required
@require_GET
def baixar_planilha(request, workspace_id, lote_id):
    lote = get_object_or_404(LoteProducao, pk=lote_id, workspace=request.workspace)
    return FileResponse(lote.planilha.open("rb"), as_attachment=True, filename=lote.nome_planilha)
