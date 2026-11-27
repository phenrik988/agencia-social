import json

import pytest
from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory, override_settings

from .middleware import TraducaoMiddleware
from .tradutor import Tradutor

DIC = {
    "Save": "Salvar",
    "Analytics": "Métricas",
    "Terms &amp; Conditions": "Termos e condições",
    "Search posts…": "Buscar posts…",
    "Saving…": "Salvando…",
    "Posts": "Posts",
    "Drafts": "Rascunhos",
    "{{ n }} draft{{ n|pluralize }}": "{{ n }} rascunho{{ n|pluralize }}",
    "{{ x|timesince }} ago": "há {{ x|timesince }}",
    "Post scheduled for {}.": "Post agendado para {}.",
    "? This will remove the account.": "? Isso vai remover o perfil.",
    "Could not save the idea. Please try again.": "Não foi possível salvar a ideia. Tente de novo.",
    "Approved": "Aprovado",
}


@pytest.fixture
def t():
    return Tradutor(DIC)


def test_texto_exato_mantem_espacos(t):
    assert t.html("<button>\n   Save\n</button>") == "<button>\n   Salvar\n</button>"


def test_entidades_html(t):
    assert t.html("<a>Terms &amp; Conditions</a>") == "<a>Termos e condições</a>"


def test_modelo_com_plural(t):
    assert t.html("<span>3 drafts</span>") == "<span>3 rascunhos</span>"
    assert t.html("<span>1 draft</span>") == "<span>1 rascunho</span>"


def test_modelo_timesince_e_python(t):
    assert t.html("<i>2 dias ago</i>") == "<i>há 2 dias</i>"
    assert t.html("<p>Post scheduled for 26/11.</p>") == "<p>Post agendado para 26/11.</p>"


def test_partes_separadas_e_frase_dentro_de_texto(t):
    assert t.html("<title>Analytics — Ana Fitness</title>") == "<title>Métricas — Ana Fitness</title>"
    assert t.html("<p>Delete Ana? This will remove the account.</p>") == "<p>Delete Ana? Isso vai remover o perfil.</p>"


def test_atributos(t):
    assert t.html('<input placeholder="Search posts…">') == '<input placeholder="Buscar posts…">'
    assert t.html('<input type="submit" value="Save">') == '<input type="submit" value="Salvar">'
    # value de campo comum é dado do usuário: não traduz
    assert t.html('<input type="text" value="Save">') == '<input type="text" value="Save">'


def test_js_traduz_frase_mas_nao_valor_interno(t):
    src = """<div x-data="{ tab: 'Drafts' }" :class="tab === 'Drafts'" x-text="saving ? 'Saving…' : 'Save'"></div>"""
    out = t.html(src)
    assert "tab: 'Drafts'" in out  # chave de objeto / estado interno
    assert "tab === 'Drafts'" in out  # comparação
    assert "Salvando…" in out and "Salvar" in out


def test_js_palavra_exibida_vs_estado():
    tr = Tradutor({"Caption": "Legenda", "Month": "Mês", "Week": "Semana", "Drafts": "Rascunhos"})
    js = (
        "get label() { return 'Caption'; } "
        "x = view === 'month' ? 'Month' : 'Week'; "
        "state = { tab: 'Drafts', other: 1 }; this.tab = 'Drafts'; go('Drafts');"
    )
    out = tr.literais_js(js)
    assert "return 'Legenda'" in out
    assert "? 'Mês' : 'Semana'" in out
    assert "tab: 'Drafts'" in out and "this.tab = 'Drafts'" in out and "go('Drafts')" in out


def test_textarea_traduz_placeholder_mas_nao_conteudo(t):
    out = t.html('<textarea placeholder="Search posts…">Save</textarea>')
    assert out == '<textarea placeholder="Buscar posts…">Save</textarea>'


def test_script_inline_e_json(t):
    out = t.html("<script>alert('Could not save the idea. Please try again.'); if (s === 'Approved') {}</script>")
    assert "Não foi possível salvar a ideia" in out
    assert "s === 'Approved'" in out
    out = t.html('<script type="application/json">{"label": "Analytics", "id": "Save"}</script>')
    assert json.loads(out.split(">", 1)[1].rsplit("<", 1)[0]) == {"label": "Métricas", "id": "Salvar"}


def test_nao_mexe_em_campos_de_texto_e_codigo(t):
    for bloco in ("<textarea>Save</textarea>", "<pre>Save</pre>", "<code>Save</code>", "<!-- Save -->"):
        assert t.html(bloco) == bloco


def test_datas_do_python(t):
    assert t.html("<h2>November 2026</h2>") == "<h2>Novembro de 2026</h2>"
    assert t.html("<h2>Thursday, November 27, 2026</h2>") == "<h2>Quinta-feira, 27 de novembro de 2026</h2>"
    assert t.html("<h2>Nov 23 – Nov 29, 2026</h2>") == "<h2>23 nov – 29 nov de 2026</h2>"
    assert t.html("<span>Mon 24</span>") == "<span>seg 24</span>"
    assert t.html("<span>Nov 27, 3:05 PM</span>") == "<span>27 nov, 15:05</span>"
    assert t.html("<span>Nov 27, 2026</span>") == "<span>27 nov 2026</span>"
    assert t.html("<b>12:30 AM</b>") == "<b>00:30</b>"
    assert t.html("<b>9:00 am</b>") == "<b>09:00</b>"
    # "May" no meio de uma frase não é data
    assert t.html("<p>You May proceed</p>") == "<p>You May proceed</p>"


def test_lang_pt_br(t):
    assert t.html('<html lang="en" class="x">') == '<html lang="pt-BR" class="x">'


@override_settings(PTBR_ATIVO=True)
def test_middleware_html_json_e_toast(monkeypatch, t):
    monkeypatch.setattr("apps.ptbr.middleware.tradutor", lambda: t)
    rf = RequestFactory()

    mw = TraducaoMiddleware(lambda r: HttpResponse("<b>Save</b>"))
    resp = mw(rf.get("/x/"))
    assert resp.content.decode() == "<b>Salvar</b>"

    def com_tamanho(r):
        resp = HttpResponse("<b>Save</b>")
        resp["Content-Length"] = str(len(resp.content))
        return resp

    resp = TraducaoMiddleware(com_tamanho)(rf.get("/x/"))
    assert resp["Content-Length"] == str(len(resp.content))

    mw = TraducaoMiddleware(lambda r: JsonResponse({"error": "Could not save the idea. Please try again."}))
    assert "Não foi possível" in mw(rf.get("/x/")).content.decode()

    def toast(r):
        resp = HttpResponse(status=204)
        resp["HX-Trigger"] = json.dumps({"showToast": {"title": "Approved"}})
        return resp

    assert json.loads(TraducaoMiddleware(toast)(rf.get("/x/"))["HX-Trigger"]) == {"showToast": {"title": "Aprovado"}}

    # API pública fica em inglês
    mw = TraducaoMiddleware(lambda r: HttpResponse("<b>Save</b>"))
    assert mw(rf.get("/api/v1/x")).content.decode() == "<b>Save</b>"


def test_fuso_do_avatar_ativado_na_pagina():
    from types import SimpleNamespace

    from django.utils import timezone

    from .middleware import FusoHorarioMiddleware

    visto = {}

    def view(request):
        visto["tz"] = str(timezone.get_current_timezone())
        return HttpResponse("ok")

    mw = FusoHorarioMiddleware(lambda r: view(r))
    req = RequestFactory().get("/x/")
    org = SimpleNamespace(default_timezone="America/Sao_Paulo")
    req.workspace = SimpleNamespace(effective_timezone="America/Sao_Paulo")
    req.org = org
    mw.process_view(req, view, (), {})
    mw(req)
    assert visto["tz"] == "America/Sao_Paulo"
    # depois da resposta volta ao padrão do servidor (UTC)
    assert str(timezone.get_current_timezone()) == "UTC"
    # fuso inválido não derruba a página
    req.workspace = SimpleNamespace(effective_timezone="Nada/Existe")
    assert mw.process_view(req, view, (), {}) is None


@override_settings(PTBR_ATIVO=False)
def test_middleware_desligado(monkeypatch, t):
    monkeypatch.setattr("apps.ptbr.middleware.tradutor", lambda: t)
    mw = TraducaoMiddleware(lambda r: HttpResponse("<b>Save</b>"))
    assert mw(RequestFactory().get("/x/")).content.decode() == "<b>Save</b>"
