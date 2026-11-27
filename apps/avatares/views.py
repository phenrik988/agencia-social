"""Tela inicial "Avatares": um contêiner por avatar (workspace), com os perfis
sociais de cada um e os números principais.

Cada avatar é um Workspace do BrightBean. Esta camada só lê os modelos
existentes (Workspace, SocialAccount, PlatformPost), sem alterar nenhum deles,
para o fork continuar fácil de atualizar com o projeto original.
"""

from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.composer.models import PlatformPost
from apps.members.decorators import require_org_role
from apps.members.models import OrgMembership, WorkspaceMembership
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace

from .models import LinkRoteado, SaudeAvatar, saude_do_avatar

PENDENTES_APROVACAO = [
    PlatformPost.Status.PENDING_REVIEW,
    PlatformPost.Status.PENDING_CLIENT,
    PlatformPost.Status.CHANGES_REQUESTED,
]


def _avatares_do_usuario(user):
    memberships = (
        WorkspaceMembership.objects.filter(user=user, workspace__is_archived=False)
        .select_related("workspace")
        .order_by("workspace__name")
    )
    return [m.workspace for m in memberships]


_PESO = {"cinza": 0, "verde": 0, "amarelo": 1, "vermelho": 2}
_COR_PERFIL = {"connected": "verde", "token_expiring": "amarelo"}


def _cor_geral(saude, perfis):
    """Semáforo do avatar: a pior cor entre conta, proxy e conexão dos perfis."""
    cores = [saude.cor_saude, saude.cor_proxy] + [_COR_PERFIL.get(p.connection_status, "vermelho") for p in perfis]
    pior = max(cores, key=lambda c: _PESO[c])
    return "verde" if _PESO[pior] == 0 else pior


@login_required
def hub(request):
    avatares = _avatares_do_usuario(request.user)
    ids = [a.id for a in avatares]

    perfis_por_avatar = {i: [] for i in ids}
    for conta in SocialAccount.objects.filter(workspace_id__in=ids).order_by("platform", "account_name"):
        perfis_por_avatar[conta.workspace_id].append(conta)

    trinta_dias = timezone.now() - timedelta(days=30)
    numeros = {
        linha["post__workspace_id"]: linha
        for linha in PlatformPost.objects.filter(post__workspace_id__in=ids)
        .values("post__workspace_id")
        .annotate(
            agendados=Count("id", filter=Q(status=PlatformPost.Status.SCHEDULED)),
            aprovacao=Count("id", filter=Q(status__in=PENDENTES_APROVACAO)),
            publicados_30d=Count(
                "id",
                filter=Q(status=PlatformPost.Status.PUBLISHED, published_at__gte=trinta_dias),
            ),
            falhas=Count("id", filter=Q(status=PlatformPost.Status.FAILED)),
        )
    }

    fichas = {f.workspace_id: f for f in SaudeAvatar.objects.filter(workspace_id__in=ids)}
    links_bio = {lk.workspace_id: lk for lk in LinkRoteado.objects.filter(workspace_id__in=ids, na_bio=True)}
    links_num = {
        linha["workspace_id"]: linha
        for linha in LinkRoteado.objects.filter(workspace_id__in=ids)
        .values("workspace_id")
        .annotate(total=Count("id"), cliques=Sum("cliques"))
    }

    cards = []
    for avatar in avatares:
        if avatar.id in fichas:
            avatar.saude_avatar = fichas[avatar.id]
        saude = saude_do_avatar(avatar)
        perfis = perfis_por_avatar[avatar.id]
        n = numeros.get(avatar.id, {})
        cards.append(
            {
                "avatar": avatar,
                "perfis": perfis,
                "seguidores": sum(p.follower_count for p in perfis),
                "agendados": n.get("agendados", 0),
                "aprovacao": n.get("aprovacao", 0),
                "publicados_30d": n.get("publicados_30d", 0),
                "falhas": n.get("falhas", 0),
                "com_problema": sum(
                    1 for p in perfis if p.connection_status != SocialAccount.ConnectionStatus.CONNECTED
                ),
                "saude": saude,
                "cor_geral": _cor_geral(saude, perfis),
                "link_bio": links_bio.get(avatar.id),
                "links_total": links_num.get(avatar.id, {}).get("total", 0),
                "links_cliques": links_num.get(avatar.id, {}).get("cliques") or 0,
            }
        )

    totais = {
        "avatares": len(cards),
        "perfis": sum(len(c["perfis"]) for c in cards),
        "seguidores": sum(c["seguidores"] for c in cards),
        "agendados": sum(c["agendados"] for c in cards),
        "aprovacao": sum(c["aprovacao"] for c in cards),
    }

    pode_criar = bool(
        request.org_membership
        and request.org_membership.org_role in (OrgMembership.OrgRole.OWNER, OrgMembership.OrgRole.ADMIN)
    )

    return render(
        request,
        "avatares/hub.html",
        {"cards": cards, "totais": totais, "pode_criar": pode_criar},
    )


@login_required
@require_POST
@require_org_role(OrgMembership.OrgRole.ADMIN)
def criar(request):
    """Cria um avatar novo (um Workspace) e volta para a tela de avatares."""
    nome = request.POST.get("name", "").strip()[:100]
    if not nome or not request.org:
        return redirect("avatares:hub")

    avatar = Workspace.objects.create(
        organization=request.org,
        name=nome,
        description=request.POST.get("description", "").strip()[:500],
    )
    WorkspaceMembership.objects.create(
        user=request.user,
        workspace=avatar,
        workspace_role=WorkspaceMembership.WorkspaceRole.OWNER,
    )
    return redirect("avatares:hub")
