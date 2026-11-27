import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.members.models import OrgMembership, WorkspaceMembership
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace


def _avatar(org, user, nome, **extra):
    ws = Workspace.objects.create(organization=org, name=nome, **extra)
    WorkspaceMembership.objects.create(user=user, workspace=ws, workspace_role=WorkspaceMembership.WorkspaceRole.OWNER)
    return ws


def _perfil(ws, handle, seguidores, status=SocialAccount.ConnectionStatus.CONNECTED):
    return SocialAccount.objects.create(
        workspace=ws,
        platform="instagram",
        account_platform_id=f"id-{handle}",
        account_name=handle,
        account_handle=handle,
        follower_count=seguidores,
        connection_status=status,
    )


@pytest.mark.django_db
def test_hub_exige_login(client):
    resp = client.get(reverse("avatares:hub"))
    assert resp.status_code == 302
    assert "/accounts/login/" in resp["Location"]


@pytest.mark.django_db
def test_pagina_inicial_abre_avatares(client, org_owner):
    client.force_login(org_owner)
    resp = client.get(reverse("dashboard"))
    assert resp.status_code == 302
    assert resp["Location"] == reverse("avatares:hub")


@pytest.mark.django_db
def test_hub_mostra_avatares_perfis_e_numeros(client, org_owner, organization):
    ana = _avatar(organization, org_owner, "Ana Fitness")
    _perfil(ana, "anafitness", 48200)
    _perfil(ana, "ana.yt", 1800, SocialAccount.ConnectionStatus.ERROR)
    _avatar(organization, org_owner, "Tech do Leo")

    client.force_login(org_owner)
    resp = client.get(reverse("avatares:hub"))
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Ana Fitness" in html and "Tech do Leo" in html
    assert "@anafitness" in html
    assert "1 com problema" in html
    cards = {c["avatar"].name: c for c in resp.context["cards"]}
    assert cards["Ana Fitness"]["seguidores"] == 50000
    assert cards["Tech do Leo"]["perfis"] == []
    assert resp.context["totais"]["perfis"] == 2


@pytest.mark.django_db
def test_hub_nao_mostra_avatar_de_quem_nao_e_membro(client, org_owner, organization):
    outro = User.objects.create_user(email="outro@example.com", password="x", tos_accepted_at=timezone.now())
    OrgMembership.objects.create(user=outro, organization=organization, org_role=OrgMembership.OrgRole.MEMBER)
    segredo = _avatar(organization, org_owner, "Avatar Secreto")
    _perfil(segredo, "perfilsecreto", 10)
    visivel = _avatar(organization, outro, "Avatar do Outro")

    client.force_login(outro)
    html = client.get(reverse("avatares:hub")).content.decode()
    assert "Avatar do Outro" in html
    assert "Avatar Secreto" not in html
    assert "perfilsecreto" not in html
    assert visivel.name in html


@pytest.mark.django_db
def test_criar_avatar(client, org_owner, organization):
    client.force_login(org_owner)
    resp = client.post(reverse("avatares:criar"), {"name": "Casa Achadinhos", "description": "achadinhos de casa"})
    assert resp.status_code == 302
    assert resp["Location"] == reverse("avatares:hub")
    ws = Workspace.objects.get(name="Casa Achadinhos")
    assert OrgMembership.objects.filter(user=org_owner, organization=ws.organization).exists()
    assert ws.description == "achadinhos de casa"
    assert WorkspaceMembership.objects.filter(user=org_owner, workspace=ws).exists()


@pytest.mark.django_db
def test_membro_comum_nao_cria_avatar(client, organization):
    membro = User.objects.create_user(email="membro@example.com", password="x", tos_accepted_at=timezone.now())
    OrgMembership.objects.create(user=membro, organization=organization, org_role=OrgMembership.OrgRole.MEMBER)
    client.force_login(membro)
    resp = client.post(reverse("avatares:criar"), {"name": "Nao pode"})
    assert resp.status_code == 403
    assert not Workspace.objects.filter(name="Nao pode").exists()
