"""Gestão e exportação das rotinas de comportamento por perfil social."""

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.members.decorators import require_workspace_role
from apps.social_accounts.models import SocialAccount

from .aquecimento import configuracao_aquecimento
from .forms import RotinaAquecimentoForm
from .models import RotinaAquecimento
from .views import _avatares_do_usuario


def _contexto(user, perfil_id=None, form=None):
    avatares = _avatares_do_usuario(user)
    ids = [avatar.id for avatar in avatares]
    perfis = list(
        SocialAccount.objects.filter(workspace_id__in=ids)
        .select_related("workspace")
        .order_by("workspace__name", "platform", "account_name")
    )
    rotinas = {
        rotina.perfil_id: rotina
        for rotina in RotinaAquecimento.objects.filter(perfil_id__in=[perfil.id for perfil in perfis])
    }
    for perfil in perfis:
        perfil.rotina = rotinas.get(perfil.id)

    perfil = None
    if perfil_id:
        perfil = get_object_or_404(SocialAccount, pk=perfil_id, workspace_id__in=ids)
    elif perfis:
        perfil = perfis[0]

    if perfil:
        rotina = rotinas.get(perfil.id) or RotinaAquecimento(perfil=perfil)
        form = form or RotinaAquecimentoForm(instance=rotina)

    return {
        "perfis": perfis,
        "perfil": perfil,
        "form": form,
        "total_ativos": sum(bool(item.rotina and item.rotina.ativo) for item in perfis),
        "total_configurados": len(rotinas),
    }


def _url_perfil(perfil):
    return f"{reverse('avatares:aquecimento')}?perfil={perfil.id}"


def _download(config, nome):
    resposta = HttpResponse(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        content_type="application/json; charset=utf-8",
    )
    resposta["Content-Disposition"] = f'attachment; filename="{nome}.json"'
    resposta["X-Content-Type-Options"] = "nosniff"
    return resposta


@login_required
def gestao(request):
    return render(request, "avatares/aquecimento.html", _contexto(request.user, request.GET.get("perfil")))


@login_required
@require_POST
@require_workspace_role("editor")
def salvar(request, workspace_id, perfil_id):
    perfil = get_object_or_404(SocialAccount, pk=perfil_id, workspace=request.workspace)
    rotina = RotinaAquecimento.objects.filter(perfil=perfil).first() or RotinaAquecimento(perfil=perfil)
    form = RotinaAquecimentoForm(request.POST, instance=rotina)
    if not form.is_valid():
        contexto = _contexto(request.user, perfil.id, form=form)
        return render(request, "avatares/aquecimento.html", contexto, status=400)
    form.save()
    messages.success(request, f"Rotina de {perfil.account_name} salva. Baixe o JSON para o executor.")
    return redirect(_url_perfil(perfil))


@login_required
def exportar_todos(request):
    ids = [avatar.id for avatar in _avatares_do_usuario(request.user)]
    rotinas = (
        RotinaAquecimento.objects.filter(perfil__workspace_id__in=ids)
        .select_related("perfil__workspace")
        .order_by("perfil__workspace__name", "perfil__platform", "perfil__account_name")
    )
    return _download(configuracao_aquecimento(rotinas), "aquecimento-perfis")


@login_required
def exportar_perfil(request, workspace_id, perfil_id):
    perfil = get_object_or_404(SocialAccount, pk=perfil_id, workspace=request.workspace)
    rotina = RotinaAquecimento.objects.filter(perfil=perfil).first() or RotinaAquecimento(perfil=perfil)
    return _download(configuracao_aquecimento([rotina]), f"aquecimento-{perfil.id}")
