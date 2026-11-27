"""Contrato JSON compartilhado pela tela e pelo executor Playwright/AdsPower."""

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

VERSAO_CONFIG = 1


def rotina_para_config(rotina):
    perfil = rotina.perfil
    workspace = perfil.workspace
    return {
        "id": str(perfil.id),
        "nome": perfil.account_name,
        "handle": perfil.account_handle,
        "avatar": {"id": str(workspace.id), "nome": workspace.name},
        "plataforma": perfil.platform,
        "adspower_perfil_id": rotina.adspower_perfil_id,
        "ativo": rotina.ativo,
        "agenda": {
            "fuso": workspace.effective_timezone,
            "dias_semana": rotina.dias_semana,
            "horario_inicio": rotina.horario_inicio.strftime("%H:%M"),
            "sessoes_por_dia": rotina.sessoes_por_dia,
            "intervalo_sessoes_min": rotina.intervalo_sessoes_min,
        },
        "comportamento": {
            "scroll_segundos": {"min": rotina.scroll_min_segundos, "max": rotina.scroll_max_segundos},
            "curtidas_por_sessao": {"min": rotina.curtidas_minimas, "max": rotina.curtidas_maximas},
            "watch_time_segundos": {"min": rotina.watch_min_segundos, "max": rotina.watch_max_segundos},
            "pausa_segundos": {"min": rotina.pausa_min_segundos, "max": rotina.pausa_max_segundos},
        },
    }


def configuracao_aquecimento(rotinas, agora=None):
    return {
        "versao": VERSAO_CONFIG,
        "gerado_em": (agora or timezone.now()).isoformat(),
        "perfis": [rotina_para_config(rotina) for rotina in rotinas],
    }


def carregar_configuracao(caminho):
    try:
        config = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Não foi possível ler o JSON: {exc}") from exc
    if config.get("versao") != VERSAO_CONFIG or not isinstance(config.get("perfis"), list):
        raise ValueError("Configuração incompatível: esperado versao=1 e uma lista de perfis.")
    return config


def validar_rotina_config(rotina):
    """Falha antes de abrir o AdsPower se um campo essencial estiver inválido."""
    campos = ("id", "plataforma", "adspower_perfil_id", "agenda", "comportamento")
    if any(campo not in rotina for campo in campos):
        raise ValueError("Rotina sem um dos campos obrigatórios: " + ", ".join(campos))
    agenda = rotina["agenda"]
    comportamento = rotina["comportamento"]
    try:
        ZoneInfo(agenda["fuso"])
    except (ZoneInfoNotFoundError, TypeError) as exc:
        raise ValueError(f"Fuso inválido na rotina {rotina['id']}: {agenda['fuso']}") from exc
    datetime.strptime(agenda["horario_inicio"], "%H:%M")
    dias = agenda["dias_semana"]
    if not isinstance(dias, list) or any(type(dia) is not int or not 0 <= dia <= 6 for dia in dias):
        raise ValueError(f"Dias da semana inválidos na rotina {rotina['id']}.")
    for nome, limites in comportamento.items():
        if type(limites.get("min")) is not int or type(limites.get("max")) is not int:
            raise ValueError(f"Limites de {nome} devem ser inteiros.")
        if limites["min"] < 0 or limites["max"] < limites["min"]:
            raise ValueError(f"Limites inválidos para {nome} na rotina {rotina['id']}.")
    if comportamento["scroll_segundos"]["min"] < 1 or comportamento["pausa_segundos"]["min"] < 1:
        raise ValueError("Scroll e pausa precisam de pelo menos 1 segundo para evitar um loop sem espera.")
    if not 1 <= agenda["sessoes_por_dia"] <= 12 or not 15 <= agenda["intervalo_sessoes_min"] <= 1440:
        raise ValueError(f"Agenda fora dos limites na rotina {rotina['id']}.")
