"""Telas por avatar: Links da bio (roteamento) e Saúde e aquecimento.

Mais o redirecionamento público ``/l/<codigo>``, que é o link que vai na bio.
"""

import socket
import time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.composer.models import PlatformPost
from apps.members.decorators import require_workspace_role

from .forms import LinkForm, SaudeForm
from .models import (
    DIAS_AQUECENDO,
    DIAS_MADURO,
    LinkRoteado,
    StatusProxy,
    TrocaDestino,
    saude_do_avatar,
    tem_link,
)

# Posts que ainda podem chegar a ser publicados
_A_CAMINHO = [
    PlatformPost.Status.DRAFT,
    PlatformPost.Status.PENDING_REVIEW,
    PlatformPost.Status.PENDING_CLIENT,
    PlatformPost.Status.APPROVED,
    PlatformPost.Status.CHANGES_REQUESTED,
    PlatformPost.Status.SCHEDULED,
    PlatformPost.Status.ON_HOLD,
]
LATENCIA_INSTAVEL_MS = 1500


def posts_com_link_travados(workspace, saude, limite=30):
    """Posts a caminho que têm link e seriam bloqueados pela trava."""
    if saude.links_liberados:
        return []
    qs = (
        PlatformPost.objects.filter(post__workspace=workspace, status__in=_A_CAMINHO)
        .select_related("post", "social_account")
        .order_by("scheduled_at")[:300]
    )
    return [pp for pp in qs if tem_link(pp.effective_caption, pp.effective_first_comment)][:limite]


def url_curta(request, link):
    return request.build_absolute_uri(reverse("link_roteado", args=[link.codigo]))


# --- Links da bio --------------------------------------------------------


@login_required
def links(request, workspace_id):
    ws = request.workspace
    lista = list(LinkRoteado.objects.filter(workspace=ws).prefetch_related("trocas"))
    for lk in lista:
        lk.url_curta = url_curta(request, lk)
        lk.form = LinkForm(instance=lk, prefix=f"l{lk.pk.hex[:8]}")
    saude = saude_do_avatar(ws)
    return render(
        request,
        "avatares/links.html",
        {
            "links": lista,
            "form_novo": LinkForm(prefix="novo", initial={"ativo": True, "na_bio": not lista}),
            "saude": saude,
            "base_curta": request.build_absolute_uri("/l/"),
        },
    )


@login_required
@require_POST
@require_workspace_role("editor")
def link_salvar(request, workspace_id, link_id=None):
    ws = request.workspace
    link = get_object_or_404(LinkRoteado, pk=link_id, workspace=ws) if link_id else None
    prefixo = f"l{link.pk.hex[:8]}" if link else "novo"
    destino_antigo = link.destino if link else None
    form = LinkForm(request.POST, instance=link, prefix=prefixo)
    if not form.is_valid():
        erros = "; ".join(
            f"{form.fields[c].label}: {' '.join(e)}" if c in form.fields else " ".join(e)
            for c, e in form.errors.items()
        )
        messages.error(request, f"Não foi possível salvar o link. {erros}")
        return redirect("avatares:links", workspace_id=ws.id)
    with transaction.atomic():
        obj = form.save(commit=False)
        obj.workspace = ws
        obj.save()
        if destino_antigo and destino_antigo != obj.destino:
            TrocaDestino.objects.create(
                link=obj, destino_antigo=destino_antigo, destino_novo=obj.destino, trocado_por=request.user
            )
    if link is None:
        messages.success(request, f"Link criado: /l/{obj.codigo}")
    elif destino_antigo != obj.destino:
        messages.success(request, f"Destino trocado. O link /l/{obj.codigo} já aponta para o novo endereço.")
    else:
        messages.success(request, "Link salvo.")
    return redirect("avatares:links", workspace_id=ws.id)


@login_required
@require_POST
@require_workspace_role("editor")
def link_apagar(request, workspace_id, link_id):
    link = get_object_or_404(LinkRoteado, pk=link_id, workspace=request.workspace)
    codigo = link.codigo
    link.delete()
    messages.success(request, f"Link /l/{codigo} apagado. Quem clicar nele agora vê “link não encontrado”.")
    return redirect("avatares:links", workspace_id=request.workspace.id)


@never_cache
@require_GET
def link_redirecionar(request, codigo):
    """Link público da bio: conta o clique e manda para o destino atual.

    Todo mundo vai para o mesmo destino (sem separar por aparelho, país ou robô).
    Redirecionamento 302, para o navegador não guardar o destino antigo.
    """
    link = LinkRoteado.objects.filter(codigo=codigo.lower(), ativo=True).only("id", "destino").first()
    if not link:
        raise Http404("Link não encontrado.")
    LinkRoteado.objects.filter(pk=link.pk).update(cliques=F("cliques") + 1, ultimo_clique_em=timezone.now())
    resp = HttpResponseRedirect(link.destino)
    resp["X-Robots-Tag"] = "noindex"
    resp["Referrer-Policy"] = "no-referrer-when-downgrade"
    return resp


# --- Saúde e aquecimento -------------------------------------------------


@login_required
def saude(request, workspace_id):
    ws = request.workspace
    ficha = saude_do_avatar(ws)
    return render(
        request,
        "avatares/saude.html",
        {
            "saude": ficha,
            "form": SaudeForm(instance=ficha),
            "travados": posts_com_link_travados(ws, ficha),
            "dias_aquecendo": DIAS_AQUECENDO,
            "dias_maduro": DIAS_MADURO,
        },
    )


@login_required
@require_POST
@require_workspace_role("editor")
def saude_salvar(request, workspace_id):
    ws = request.workspace
    ficha = saude_do_avatar(ws)
    status_antes = ficha.proxy_status
    form = SaudeForm(request.POST, instance=ficha)
    if not form.is_valid():
        ctx = {
            "saude": ficha,
            "form": form,
            "travados": [],
            "dias_aquecendo": DIAS_AQUECENDO,
            "dias_maduro": DIAS_MADURO,
        }
        return render(request, "avatares/saude.html", ctx, status=400)
    obj = form.save(commit=False)
    obj.workspace = ws
    if obj.proxy_status != status_antes:
        obj.proxy_verificado_em = timezone.now()
        obj.proxy_latencia_ms = None
    obj.save()
    messages.success(request, "Saúde e aquecimento salvos.")
    return redirect("avatares:saude", workspace_id=ws.id)


def testar_conexao(host: str, porta: int, timeout: float = 4.0):
    """Abre uma conexão TCP com o proxy. Retorna (status, latência em ms)."""
    inicio = time.monotonic()
    try:
        with socket.create_connection((host, porta), timeout=timeout):
            pass
    except OSError:
        return StatusProxy.SEM_CONEXAO, None
    ms = int((time.monotonic() - inicio) * 1000)
    return (StatusProxy.INSTAVEL if ms > LATENCIA_INSTAVEL_MS else StatusProxy.OK), ms


@login_required
@require_POST
@require_workspace_role("editor")
def proxy_testar(request, workspace_id):
    ws = request.workspace
    ficha = saude_do_avatar(ws)
    if not ficha.proxy_host or not ficha.proxy_porta:
        messages.error(request, "Preencha o endereço e a porta do proxy e salve antes de testar.")
        return redirect("avatares:saude", workspace_id=ws.id)
    status, ms = testar_conexao(ficha.proxy_host, ficha.proxy_porta)
    ficha.proxy_status, ficha.proxy_latencia_ms, ficha.proxy_verificado_em = status, ms, timezone.now()
    ficha.save()
    if status == StatusProxy.SEM_CONEXAO:
        messages.error(request, "Proxy sem conexão: não respondeu em 4 segundos.")
    else:
        messages.success(request, f"Proxy respondeu em {ms} ms ({StatusProxy(status).label.lower()}).")
    return redirect("avatares:saude", workspace_id=ws.id)
