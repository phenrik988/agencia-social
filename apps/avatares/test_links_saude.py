import contextlib
from datetime import timedelta
from unittest import mock

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.composer.models import PlatformPost, Post
from apps.members.models import WorkspaceMembership
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace

from .models import (
    Estagio,
    LinkRoteado,
    Marketplace,
    SaudeAvatar,
    StatusProxy,
    TrocaDestino,
    detectar_marketplace,
    saude_do_avatar,
    tem_link,
)
from .travas import motivo_trava


def _avatar(org, user, nome="Ana", papel=WorkspaceMembership.WorkspaceRole.OWNER):
    ws = Workspace.objects.create(organization=org, name=nome)
    WorkspaceMembership.objects.create(user=user, workspace=ws, workspace_role=papel)
    return ws


def _ficha(ws, dias, **extra):
    return SaudeAvatar.objects.create(
        workspace=ws, inicio_aquecimento=timezone.localdate() - timedelta(days=dias), **extra
    )


def _post(ws, legenda, comentario=""):
    conta, _ = SocialAccount.objects.get_or_create(
        workspace=ws,
        platform="instagram",
        account_platform_id="ig-1",
        defaults={"account_name": "a", "account_handle": "a"},
    )
    post = Post.objects.create(workspace=ws, caption=legenda, first_comment=comentario)
    return PlatformPost.objects.create(post=post, social_account=conta, status=PlatformPost.Status.SCHEDULED)


# --- Detecção ---------------------------------------------------------------


def test_tem_link():
    assert tem_link("compre aqui https://shopee.com.br/x")
    assert tem_link("link: shope.ee/abc123")
    assert tem_link("www.amazon.com.br")
    assert tem_link("", "no comentário: amzn.to/xyz")
    assert not tem_link("Treino de 15 minutos. Link na bio!")
    assert not tem_link("R$ 29,90 e 3.5 estrelas")


def test_detectar_marketplace():
    assert detectar_marketplace("https://s.shopee.com.br/abc") == Marketplace.SHOPEE
    assert detectar_marketplace("https://mercadolivre.com/sec/1x") == Marketplace.MERCADO_LIVRE
    assert detectar_marketplace("https://amzn.to/3x") == Marketplace.AMAZON
    assert detectar_marketplace("https://exemplo.com") == Marketplace.OUTRO


# --- Estágio e trava ------------------------------------------------------------


@pytest.mark.django_db
def test_estagios_pelos_dias(organization, org_owner):
    ws = _avatar(organization, org_owner)
    f = _ficha(ws, 2)
    assert f.estagio == Estagio.NOVO and not f.links_liberados
    f.inicio_aquecimento = timezone.localdate() - timedelta(days=10)
    assert f.estagio == Estagio.AQUECENDO and not f.links_liberados
    f.inicio_aquecimento = timezone.localdate() - timedelta(days=30)
    assert f.estagio == Estagio.MADURO and f.links_liberados
    f.saude_conta = "checkpoint"
    assert not f.links_liberados and "checkpoint" in f.motivo_trava_links
    f.saude_conta = "ativa"
    f.estagio_manual = Estagio.NOVO
    assert f.estagio == Estagio.NOVO


@pytest.mark.django_db
def test_sem_ficha_conta_desde_a_criacao(organization, org_owner):
    ws = _avatar(organization, org_owner)
    f = saude_do_avatar(ws)
    assert f.pk is None and f.estagio == Estagio.NOVO


@pytest.mark.django_db
def test_trava_so_pega_post_com_link(organization, org_owner):
    ws = _avatar(organization, org_owner)
    _ficha(ws, 3)
    assert motivo_trava(_post(ws, "sem link aqui")) == ""
    assert "aquecimento" in motivo_trava(_post(ws, "vem: https://shopee.com.br/x"))
    assert motivo_trava(_post(ws, "legenda limpa", comentario="link amzn.to/abc"))


@pytest.mark.django_db
def test_worker_falha_post_travado_sem_enviar(organization, org_owner):
    from apps.publisher.engine import PublishEngine

    ws = _avatar(organization, org_owner)
    _ficha(ws, 3)
    pp = _post(ws, "compre https://shopee.com.br/x")
    PlatformPost.objects.filter(pk=pp.pk).update(status=PlatformPost.Status.PUBLISHING)
    pp.refresh_from_db()
    with mock.patch.object(PublishEngine, "_dispatch_to_provider") as envio:
        resultado = PublishEngine()._publish_platform_post(pp)
    envio.assert_not_called()
    assert resultado["success"] is False
    pp.refresh_from_db()
    assert pp.status == PlatformPost.Status.FAILED
    assert "trava de segurança" in pp.publish_error


@pytest.mark.django_db
def test_worker_deixa_passar_avatar_maduro(organization, org_owner):
    from apps.publisher.engine import PublishEngine

    ws = _avatar(organization, org_owner)
    _ficha(ws, 40)
    pp = _post(ws, "compre https://shopee.com.br/x")
    with (
        mock.patch.object(
            PublishEngine, "_dispatch_to_provider", return_value={"success": False, "error": "x"}
        ) as envio,
        contextlib.suppress(Exception),
    ):
        PublishEngine()._publish_platform_post(pp)
    envio.assert_called_once()


# --- Links ------------------------------------------------------------------


@pytest.mark.django_db
def test_redirecionamento_conta_clique_e_respeita_ativo(client, organization, org_owner):
    ws = _avatar(organization, org_owner)
    lk = LinkRoteado.objects.create(workspace=ws, titulo="Mop", destino="https://shopee.com.br/mop")
    assert lk.codigo and lk.marketplace == Marketplace.SHOPEE
    resp = client.get(f"/l/{lk.codigo}")
    assert resp.status_code == 302 and resp["Location"] == "https://shopee.com.br/mop"
    assert "no-store" in resp.get("Cache-Control", "") or "max-age=0" in resp.get("Cache-Control", "")
    lk.refresh_from_db()
    assert lk.cliques == 1 and lk.ultimo_clique_em
    lk.ativo = False
    lk.save()
    assert client.get(f"/l/{lk.codigo}").status_code == 404


@pytest.mark.django_db
def test_um_link_da_bio_por_avatar(organization, org_owner):
    ws = _avatar(organization, org_owner)
    a = LinkRoteado.objects.create(workspace=ws, titulo="A", destino="https://a.com", na_bio=True)
    LinkRoteado.objects.create(workspace=ws, titulo="B", destino="https://b.com", na_bio=True)
    a.refresh_from_db()
    assert not a.na_bio


@pytest.mark.django_db
def test_trocar_destino_mantem_codigo_e_guarda_historico(client, organization, org_owner):
    ws = _avatar(organization, org_owner)
    client.force_login(org_owner)
    resp = client.post(
        reverse("avatares:link_criar", kwargs={"workspace_id": ws.id}),
        {
            "novo-titulo": "Mop",
            "novo-destino": "https://shopee.com.br/v1",
            "novo-codigo": "mop",
            "novo-marketplace": "outro",
            "novo-produto_catalogo_id": "7712345",
            "novo-na_bio": "on",
            "novo-ativo": "on",
        },
    )
    assert resp.status_code == 302
    lk = LinkRoteado.objects.get(codigo="mop")
    assert lk.produto_catalogo_id == "7712345" and lk.marketplace == Marketplace.SHOPEE
    p = f"l{lk.pk.hex[:8]}"
    client.post(
        reverse("avatares:link_salvar", kwargs={"workspace_id": ws.id, "link_id": lk.id}),
        {
            f"{p}-titulo": "Mop",
            f"{p}-destino": "https://shopee.com.br/v2",
            f"{p}-codigo": "mop",
            f"{p}-marketplace": "shopee",
            f"{p}-ativo": "on",
        },
    )
    lk.refresh_from_db()
    assert lk.codigo == "mop" and lk.destino == "https://shopee.com.br/v2"
    troca = TrocaDestino.objects.get(link=lk)
    assert troca.destino_antigo.endswith("/v1") and troca.trocado_por == org_owner
    assert client.get("/l/mop")["Location"] == "https://shopee.com.br/v2"
    pagina = client.get(reverse("avatares:links", kwargs={"workspace_id": ws.id})).content.decode()
    assert "/l/mop" in pagina and "7712345" in pagina


@pytest.mark.django_db
def test_visualizador_nao_edita_links(client, organization, org_owner, django_user_model):
    dono_ws = _avatar(organization, org_owner)
    leitor = django_user_model.objects.create_user(
        email="leitor@x.com", password="x-Senha-123", tos_accepted_at=timezone.now()
    )
    WorkspaceMembership.objects.create(
        user=leitor, workspace=dono_ws, workspace_role=WorkspaceMembership.WorkspaceRole.VIEWER
    )
    client.force_login(leitor)
    resp = client.post(
        reverse("avatares:link_criar", kwargs={"workspace_id": dono_ws.id}),
        {"novo-titulo": "X", "novo-destino": "https://x.com", "novo-ativo": "on"},
    )
    assert resp.status_code == 403
    assert not LinkRoteado.objects.exists()


@pytest.mark.django_db
def test_links_de_outro_avatar_sao_protegidos(client, organization, org_owner, django_user_model):
    ws = _avatar(organization, org_owner)
    lk = LinkRoteado.objects.create(workspace=ws, titulo="A", destino="https://a.com")
    estranho = django_user_model.objects.create_user(
        email="e@x.com", password="x-Senha-123", tos_accepted_at=timezone.now()
    )
    outro = Workspace.objects.create(organization=organization, name="Outro")
    WorkspaceMembership.objects.create(
        user=estranho, workspace=outro, workspace_role=WorkspaceMembership.WorkspaceRole.OWNER
    )
    client.force_login(estranho)
    # o link não é do avatar "outro": 404
    resp = client.post(reverse("avatares:link_apagar", kwargs={"workspace_id": outro.id, "link_id": lk.id}))
    assert resp.status_code == 404
    # e o avatar do link não é dele: 403
    assert client.get(reverse("avatares:links", kwargs={"workspace_id": ws.id})).status_code == 403
    assert LinkRoteado.objects.filter(pk=lk.pk).exists()


# --- Saúde ------------------------------------------------------------------


@pytest.mark.django_db
def test_salvar_saude_e_cores_no_hub(client, organization, org_owner):
    ws = _avatar(organization, org_owner)
    client.force_login(org_owner)
    resp = client.post(
        reverse("avatares:saude_salvar", kwargs={"workspace_id": ws.id}),
        {
            "inicio_aquecimento": (timezone.localdate() - timedelta(days=9)).isoformat(),
            "estagio_manual": "",
            "saude_conta": "checkpoint",
            "proxy_status": "instavel",
            "proxy_host": "",
            "proxy_porta": "",
            "observacoes": "",
        },
    )
    assert resp.status_code == 302
    f = SaudeAvatar.objects.get(workspace=ws)
    assert f.estagio == Estagio.AQUECENDO and f.proxy_verificado_em
    card = client.get(reverse("avatares:hub")).context["cards"][0]
    assert card["cor_geral"] == "amarelo"
    assert card["saude"].cor_saude == "amarelo" and card["saude"].cor_proxy == "amarelo"
    pagina = client.get(reverse("avatares:saude", kwargs={"workspace_id": ws.id})).content.decode()
    assert "Travados" in pagina


@pytest.mark.django_db
def test_banida_fica_vermelho(client, organization, org_owner):
    ws = _avatar(organization, org_owner)
    _ficha(ws, 40, saude_conta="banida", proxy_status=StatusProxy.OK)
    client.force_login(org_owner)
    card = client.get(reverse("avatares:hub")).context["cards"][0]
    assert card["cor_geral"] == "vermelho"


@pytest.mark.django_db
def test_testar_proxy(client, organization, org_owner):
    ws = _avatar(organization, org_owner)
    _ficha(ws, 1, proxy_host="proxy.exemplo", proxy_porta=8080)
    client.force_login(org_owner)
    url = reverse("avatares:proxy_testar", kwargs={"workspace_id": ws.id})
    with mock.patch("apps.avatares.views_avatar.socket.create_connection", side_effect=OSError):
        client.post(url)
    assert SaudeAvatar.objects.get(workspace=ws).proxy_status == StatusProxy.SEM_CONEXAO
    with mock.patch("apps.avatares.views_avatar.socket.create_connection"):
        client.post(url)
    f = SaudeAvatar.objects.get(workspace=ws)
    assert f.proxy_status == StatusProxy.OK and f.proxy_latencia_ms is not None
