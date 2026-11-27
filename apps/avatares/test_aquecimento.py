import json
from datetime import datetime, time
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse

from apps.accounts.models import User
from apps.members.models import WorkspaceMembership
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace

from .aquecimento import rotina_para_config
from .automation import executar_comportamento, iniciar_adspower, rotinas_devidas
from .models import RotinaAquecimento


def _perfil(organization, user, nome="Ana Fitness", papel=WorkspaceMembership.WorkspaceRole.OWNER):
    avatar = Workspace.objects.create(organization=organization, name=nome, timezone="America/Sao_Paulo")
    WorkspaceMembership.objects.create(user=user, workspace=avatar, workspace_role=papel)
    return SocialAccount.objects.create(
        workspace=avatar,
        platform="instagram",
        account_platform_id=f"ig-{nome}",
        account_name=nome,
        account_handle=nome.lower().replace(" ", "."),
    )


def _dados(perfil, **extra):
    dados = {
        "ativo": "on",
        "adspower_perfil_id": "ads-123",
        "dias_semana": ["0", "2", "4"],
        "horario_inicio": "09:00",
        "sessoes_por_dia": 2,
        "intervalo_sessoes_min": 180,
        "scroll_min_segundos": 30,
        "scroll_max_segundos": 90,
        "curtidas_minimas": 1,
        "curtidas_maximas": 3,
        "watch_min_segundos": 5,
        "watch_max_segundos": 30,
        "pausa_min_segundos": 2,
        "pausa_max_segundos": 6,
    }
    dados.update(extra)
    return dados


@pytest.mark.django_db
def test_gestao_salva_rotina_e_exporta_json(client, organization, org_owner):
    perfil = _perfil(organization, org_owner)
    client.force_login(org_owner)
    pagina = client.get(reverse("avatares:aquecimento"))
    assert pagina.status_code == 200
    assert "Gestão de Aquecimento" in pagina.content.decode()

    resposta = client.post(
        reverse("avatares:aquecimento_salvar", kwargs={"workspace_id": perfil.workspace_id, "perfil_id": perfil.id}),
        _dados(perfil),
    )
    assert resposta.status_code == 302
    rotina = RotinaAquecimento.objects.get(perfil=perfil)
    assert rotina.ativo and rotina.dias_semana == [0, 2, 4]
    assert rotina.curtidas_maximas == 3 and rotina.watch_min_segundos == 5

    download = client.get(reverse("avatares:aquecimento_exportar"))
    assert download.status_code == 200
    assert download["Content-Type"] == "application/json; charset=utf-8"
    assert "attachment" in download["Content-Disposition"]
    payload = json.loads(download.content)
    assert payload["versao"] == 1 and len(payload["perfis"]) == 1
    config = payload["perfis"][0]
    assert config["id"] == str(perfil.id) and config["adspower_perfil_id"] == "ads-123"
    assert config["agenda"] == {
        "fuso": "America/Sao_Paulo",
        "dias_semana": [0, 2, 4],
        "horario_inicio": "09:00",
        "sessoes_por_dia": 2,
        "intervalo_sessoes_min": 180,
    }
    assert config["comportamento"]["scroll_segundos"] == {"min": 30, "max": 90}
    assert config["comportamento"]["curtidas_por_sessao"] == {"min": 1, "max": 3}
    assert config["comportamento"]["watch_time_segundos"] == {"min": 5, "max": 30}
    assert "oauth_access_token" not in download.content.decode()


@pytest.mark.django_db
def test_formulario_rejeita_intervalos_invertidos_e_ativo_sem_adspower(client, organization, org_owner):
    perfil = _perfil(organization, org_owner)
    client.force_login(org_owner)
    url = reverse("avatares:aquecimento_salvar", kwargs={"workspace_id": perfil.workspace_id, "perfil_id": perfil.id})
    resposta = client.post(url, _dados(perfil, scroll_min_segundos=100, scroll_max_segundos=20))
    assert resposta.status_code == 400
    assert "maior ou igual" in resposta.content.decode()
    resposta = client.post(url, _dados(perfil, adspower_perfil_id=""))
    assert resposta.status_code == 400
    assert not RotinaAquecimento.objects.exists()


@pytest.mark.django_db
def test_viewer_nao_salva_e_exportacao_isola_outros_avatares(client, organization, org_owner):
    perfil = _perfil(organization, org_owner)
    RotinaAquecimento.objects.create(perfil=perfil, ativo=True, adspower_perfil_id="segredo-nao-usar")
    leitor = User.objects.create_user(
        email="leitor-aquecimento@example.com", password="x", tos_accepted_at=perfil.created_at
    )
    WorkspaceMembership.objects.create(
        user=leitor, workspace=perfil.workspace, workspace_role=WorkspaceMembership.WorkspaceRole.VIEWER
    )
    client.force_login(leitor)
    resposta = client.post(
        reverse("avatares:aquecimento_salvar", kwargs={"workspace_id": perfil.workspace_id, "perfil_id": perfil.id}),
        _dados(perfil),
    )
    assert resposta.status_code == 403
    assert RotinaAquecimento.objects.get(perfil=perfil).adspower_perfil_id == "segredo-nao-usar"

    outro = User.objects.create_user(
        email="outro-aquecimento@example.com", password="x", tos_accepted_at=perfil.created_at
    )
    client.force_login(outro)
    assert client.get(reverse("avatares:aquecimento")).status_code == 200
    assert json.loads(client.get(reverse("avatares:aquecimento_exportar")).content)["perfis"] == []
    assert (
        client.get(
            reverse(
                "avatares:aquecimento_exportar_perfil",
                kwargs={"workspace_id": perfil.workspace_id, "perfil_id": perfil.id},
            )
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_executor_respeita_fuso_dia_e_minuto(organization, org_owner):
    perfil = _perfil(organization, org_owner)
    rotina = RotinaAquecimento.objects.create(
        perfil=perfil,
        ativo=True,
        adspower_perfil_id="ads-123",
        dias_semana=[4],
        horario_inicio=time(9, 0),
        sessoes_por_dia=2,
        intervalo_sessoes_min=180,
    )
    config = {"perfis": [rotina_para_config(rotina)]}
    # 27/11/2026 é sexta; 12:00:30 UTC = 09:00:30 em São Paulo.
    no_horario = datetime(2026, 11, 27, 12, 0, 30, tzinfo=ZoneInfo("UTC"))
    assert rotinas_devidas(config, agora=no_horario) == config["perfis"]
    assert rotinas_devidas(config, agora=no_horario.replace(minute=1)) == []
    sabado = datetime(2026, 11, 28, 12, 0, tzinfo=ZoneInfo("UTC"))
    assert rotinas_devidas(config, agora=sabado) == []
    assert rotinas_devidas(config, agora=sabado, forcar=True) == config["perfis"]
    assert rotinas_devidas(config, agora=no_horario, perfil="ads-123") == config["perfis"]
    assert rotinas_devidas(config, agora=no_horario, perfil="outro") == []


def test_comportamento_executa_scroll_sem_dependencia_de_browser():
    page = mock.Mock()
    rotina = {
        "plataforma": "tiktok",
        "comportamento": {
            "scroll_segundos": {"min": 5, "max": 5},
            "curtidas_por_sessao": {"min": 0, "max": 0},
            "watch_time_segundos": {"min": 0, "max": 0},
            "pausa_segundos": {"min": 5, "max": 5},
        },
    }
    pausas = []
    resultado = executar_comportamento(page, rotina, sleeper=pausas.append)
    page.mouse.wheel.assert_called_once()
    assert pausas == [5]
    assert resultado == {"duracao_segundos": 5, "curtidas": 0, "curtidas_alvo": 0}


def test_adspower_devolve_endpoint_cdp():
    resposta = mock.MagicMock()
    resposta.read.return_value = json.dumps({"code": 0, "data": {"ws": {"selenium": "127.0.0.1:54321"}}}).encode()
    resposta.__enter__.return_value = resposta
    with mock.patch("apps.avatares.automation.urlopen", return_value=resposta) as chamada:
        assert iniciar_adspower("ads-123", "http://localhost:50325") == "http://127.0.0.1:54321"
    assert "user_id=ads-123" in chamada.call_args.args[0]
