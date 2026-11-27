"""Executor local de rotinas exportadas pela Gestão de Aquecimento.

Não faz login nem contorna checkpoints: usa a sessão já existente no perfil
AdsPower e interrompe a rotina se a rede pedir login ou verificação.
"""

import json
import random
import time
from datetime import datetime, timedelta
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from .aquecimento import validar_rotina_config

FEEDS = {
    "instagram": "https://www.instagram.com/reels/",
    "tiktok": "https://www.tiktok.com/foryou",
    "youtube": "https://www.youtube.com/shorts/",
}
SELETORES_CURTIR = {
    "instagram": (
        'button[aria-label="Curtir"]',
        'button[aria-label="Like"]',
        '[role="button"][aria-label="Curtir"]',
        '[role="button"][aria-label="Like"]',
    ),
    "tiktok": (
        '[data-e2e="like-icon"]',
        'button[aria-label^="Curtir"]',
        'button[aria-label^="Like video"]',
    ),
    "youtube": (
        'button[aria-label^="Curtir"]',
        'button[aria-label^="Like this video"]',
        "ytd-like-button-renderer button",
    ),
}


def rotinas_devidas(config, agora=None, forcar=False, perfil=None):
    """Seleciona sessões no minuto atual; ``forcar`` executa sem olhar a agenda."""
    selecionadas = []
    for rotina in config["perfis"]:
        if perfil and perfil not in (rotina.get("id"), rotina.get("adspower_perfil_id")):
            continue
        if not rotina.get("ativo"):
            continue
        validar_rotina_config(rotina)
        if forcar:
            selecionadas.append(rotina)
            continue
        agenda = rotina["agenda"]
        local = (agora or datetime.now(ZoneInfo(agenda["fuso"]))).astimezone(ZoneInfo(agenda["fuso"]))
        if local.weekday() not in agenda["dias_semana"]:
            continue
        inicio = datetime.strptime(agenda["horario_inicio"], "%H:%M").replace(
            year=local.year, month=local.month, day=local.day, tzinfo=local.tzinfo
        )
        for indice in range(agenda["sessoes_por_dia"]):
            horario = inicio + timedelta(minutes=indice * agenda["intervalo_sessoes_min"])
            if timedelta(0) <= local - horario < timedelta(minutes=1):
                selecionadas.append(rotina)
                break
    return selecionadas


def iniciar_adspower(perfil_id, base_url):
    """Abre o perfil pela API local e devolve o endpoint CDP."""
    url = f"{base_url.rstrip('/')}/api/v1/browser/start?{urlencode({'user_id': perfil_id})}"
    try:
        with urlopen(url, timeout=30) as resposta:
            payload = json.loads(resposta.read().decode("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"AdsPower não respondeu em {base_url}: {exc}") from exc
    selenium = (payload.get("data") or {}).get("ws", {}).get("selenium")
    if payload.get("code") != 0 or not selenium:
        raise RuntimeError(f"AdsPower recusou o perfil {perfil_id}: {payload.get('msg') or payload}")
    return selenium if str(selenium).startswith("http") else f"http://{selenium}"


def _plataforma(nome):
    if nome.startswith("instagram"):
        return "instagram"
    if nome in ("tiktok", "youtube"):
        return nome
    raise ValueError(f"Plataforma sem executor de aquecimento: {nome}")


def _tentar_curtir(page, plataforma):
    from playwright.sync_api import Error as PlaywrightError

    for seletor in SELETORES_CURTIR[plataforma]:
        try:
            page.locator(seletor).first.click(timeout=1500)
            return True
        except PlaywrightError:
            continue
    return False


def executar_comportamento(page, rotina, rng=None, sleeper=time.sleep):
    """Executa uma sessão e devolve os números realmente realizados."""
    rng = rng or random.Random()
    comportamento = rotina["comportamento"]
    total = rng.randint(comportamento["scroll_segundos"]["min"], comportamento["scroll_segundos"]["max"])
    alvo_curtidas = rng.randint(
        comportamento["curtidas_por_sessao"]["min"], comportamento["curtidas_por_sessao"]["max"]
    )
    intervalo_curtida = total / (alvo_curtidas + 1)
    proxima_curtida = intervalo_curtida
    decorrido = 0
    curtidas = 0
    plataforma = _plataforma(rotina["plataforma"])

    while decorrido < total:
        watch = rng.randint(comportamento["watch_time_segundos"]["min"], comportamento["watch_time_segundos"]["max"])
        watch = min(watch, total - decorrido)
        if watch:
            sleeper(watch)
            decorrido += watch
        if alvo_curtidas > curtidas and decorrido >= proxima_curtida:
            if _tentar_curtir(page, plataforma):
                curtidas += 1
            proxima_curtida += intervalo_curtida
        page.mouse.wheel(0, rng.randint(450, 950))
        pausa = rng.randint(comportamento["pausa_segundos"]["min"], comportamento["pausa_segundos"]["max"])
        sleeper(pausa)
        decorrido += pausa

    return {"duracao_segundos": decorrido, "curtidas": curtidas, "curtidas_alvo": alvo_curtidas}


def executar_rotina(rotina, adspower_url):
    """Conecta Playwright ao AdsPower por CDP e executa uma única sessão."""
    validar_rotina_config(rotina)
    plataforma = _plataforma(rotina["plataforma"])
    endpoint = iniciar_adspower(rotina["adspower_perfil_id"], adspower_url)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Instale as dependências do projeto (pip install -r requirements.txt).") from exc

    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(endpoint, timeout=30_000)
        contexto = browser.contexts[0] if browser.contexts else browser.new_context()
        page = contexto.pages[0] if contexto.pages else contexto.new_page()
        page.bring_to_front()
        page.goto(FEEDS[plataforma], wait_until="domcontentloaded", timeout=60_000)
        if any(trecho in page.url.lower() for trecho in ("/login", "/challenge", "/checkpoint")):
            raise RuntimeError(f"{rotina['nome']} precisa de login/verificação; nenhuma ação foi executada.")
        return executar_comportamento(page, rotina)
