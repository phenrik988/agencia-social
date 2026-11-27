"""Tradução da interface para PT-BR sem alterar os templates originais.

Por que assim: o BrightBean tem ~250 templates com o texto em inglês escrito
direto no HTML. Trocar texto por texto nos arquivos criaria conflito toda vez
que o projeto original fosse atualizado. Aqui o HTML pronto passa por um
dicionário inglês → português (``dicionario.json``) antes de ir ao navegador.

Como um texto é traduzido (na ordem):
1. Igual a uma chave do dicionário (ignorando espaços extras e entidades HTML).
2. Igual a um "modelo" com variáveis: chaves com ``{{ var }}`` (templates) ou
   ``{}`` (Python) viram expressões regulares. Ex.: "{{ n }} draft{{ n|pluralize }}".
3. Texto composto por partes separadas por " — ", " · " ou " | ": cada parte.
4. Frases conhecidas (2+ palavras) dentro de um texto maior são trocadas.

Também traduz atributos visíveis (placeholder, title, aria-label, alt…),
strings dentro de JavaScript das telas (só quando batem exatamente com uma
chave) e mensagens JSON/HX-Trigger (toasts).
"""

from __future__ import annotations

import html
import json
import re
from functools import lru_cache
from pathlib import Path

ARQUIVO = Path(__file__).with_name("dicionario.json")

RE_VAR_TPL = re.compile(r"{{.*?}}")
RE_SEPARADORES = re.compile(r"(\s+[—·|-]\s+)")
LETRA = re.compile(r"[A-Za-z]{2,}")

# Blocos copiados como estão (com tratamento próprio para script).
RE_BLOCOS = re.compile(
    r"(<!--.*?-->|<script\b[^>]*>.*?</script\s*>|<style\b.*?</style\s*>|<textarea\b.*?</textarea\s*>"
    # Tag comum: respeita aspas, porque atributos Alpine podem conter "=>" e ">".
    r"""|<pre\b.*?</pre\s*>|<code\b.*?</code\s*>|<[a-zA-Z/!?](?:[^>"']|"[^"]*"|'[^']*')*>)""",
    re.S | re.I,
)
RE_SCRIPT = re.compile(r"(<script\b[^>]*>)(.*?)(</script\s*>)", re.S | re.I)
ATTRS_TEXTO = ("placeholder", "title", "aria-label", "alt", "data-tooltip", "data-title", "label")
RE_ATTR = re.compile(r'(\s)([:@]?[\w:.-]+)(\s*=\s*)(")([^"]*)(")', re.S)
RE_LITERAL = re.compile(r"(?<![\w$])(['\"`])((?:(?!\1)[^\\\n]|\\.)*)\1")
JS_PALAVRAS = {
    "Save", "Saved", "Cancel", "Close", "Delete", "Deleted", "Remove", "Edit", "Retry", "Done",
    "Error", "Failed", "Sent", "Copied", "Copy", "Upload", "Uploaded", "Publish", "Schedule",
    "Approve", "Reject", "Send", "Apply", "Confirm", "Continue", "Back", "Next", "Search",
}  # fmt: skip
RE_INPUT_BOTAO = re.compile(r'^<input\b[^>]*\btype\s*=\s*"(?:submit|button)"', re.I)


MESES = dict(
    zip(
        [
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ],
        [
            "janeiro",
            "fevereiro",
            "março",
            "abril",
            "maio",
            "junho",
            "julho",
            "agosto",
            "setembro",
            "outubro",
            "novembro",
            "dezembro",
        ],
        strict=True,
    )
)
MESES_ABREV = dict(
    zip(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"],
        strict=True,
    )
)
DIAS = dict(
    zip(
        ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"],
        strict=True,
    )
)
DIAS_ABREV = dict(
    zip(
        ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"],
        strict=True,
    )
)
_M = "|".join(MESES)
_MA = "|".join(MESES_ABREV)
_D = "|".join(DIAS)
RE_MES_ANO = re.compile(rf"^({_M}) (\d{{4}})$")
RE_DIA_COMPLETO = re.compile(rf"^({_D}), ({_M}) (\d{{1,2}}), (\d{{4}})$")
RE_SEMANA = re.compile(rf"^({_MA}) (\d{{1,2}}) ([–-]) ({_MA}) (\d{{1,2}}), (\d{{4}})$")
RE_NOMES_DATA = re.compile(rf"\b({_M}|{_D}|{_MA}|{'|'.join(DIAS_ABREV)})\b")
RE_SO_DATA = re.compile(
    rf"^(?:(?:{_M}|{_D}|{_MA}|{'|'.join(DIAS_ABREV)})\.?|\d{{1,4}}(?:st|nd|rd|th)?|[,–:/\-\s]|AM|PM|am|pm)+$"
)


RE_HORA_12 = re.compile(r"\b(\d{1,2}):(\d{2})\s?(AM|PM|am|pm)\b")
RE_SO_HORA = re.compile(r"^\d{1,2}:\d{2}\s?(AM|PM|am|pm)$")
RE_MES_DIA = re.compile(rf"^({_MA}|{_M}) (\d{{1,2}})(,\s*\d{{4}})?(,\s*\d{{1,2}}:\d{{2}})?$")


def _hora_24(m) -> str:
    h, minuto, ampm = int(m[1]), m[2], m[3].upper()
    if ampm == "PM" and h != 12:
        h += 12
    if ampm == "AM" and h == 12:
        h = 0
    return f"{h:02d}:{minuto}"


def _data(s: str) -> str | None:
    """Datas e horas geradas em inglês (strftime, |date) no formato brasileiro."""
    if not RE_SO_DATA.match(s):
        return None
    if RE_SO_HORA.match(s):
        return RE_HORA_12.sub(_hora_24, s)
    if not RE_NOMES_DATA.search(s):
        return None
    s = RE_HORA_12.sub(_hora_24, s)
    m = RE_MES_DIA.match(s)
    if m:  # "Nov 27, 15:00" -> "27 nov, 15:00" · "Nov 27, 2026" -> "27 nov 2026"
        mes = MESES_ABREV.get(m[1]) or MESES[m[1]]
        ano = f" {m[3].strip(', ')}" if m[3] else ""
        return f"{int(m[2])} {mes}{ano}{m[4] or ''}"
    m = RE_MES_ANO.match(s)
    if m:
        return f"{MESES[m[1]].capitalize()} de {m[2]}"
    m = RE_DIA_COMPLETO.match(s)
    if m:
        return f"{DIAS[m[1]].capitalize()}, {int(m[3])} de {MESES[m[2]]} de {m[4]}"
    m = RE_SEMANA.match(s)
    if m:
        return f"{int(m[2])} {MESES_ABREV[m[1]]} {m[3]} {int(m[5])} {MESES_ABREV[m[4]]} de {m[6]}"
    nomes = {**MESES, **DIAS, **MESES_ABREV, **DIAS_ABREV}
    return RE_NOMES_DATA.sub(lambda mm: nomes[mm[1]], s)


def _norm(s: str) -> str:
    return " ".join(html.unescape(s).split())


class Tradutor:
    def __init__(self, dicionario: dict[str, str]):
        self._profundidade = 0
        self.exatos: dict[str, str] = {}
        self.modelos: list[tuple[str, re.Pattern, str, list]] = []
        for en, pt in dicionario.items():
            if not isinstance(pt, str) or not pt.strip():
                continue
            en_n = _norm(en)
            if en_n == _norm(pt):
                continue
            if "{{" in en or "{}" in en:
                self._add_modelo(en_n, _norm(pt))
            else:
                self.exatos[en_n] = _norm(pt)
        # Índice das frases conhecidas (2+ palavras) pela primeira "palavra", para achar
        # frases dentro de textos maiores sem uma regex gigante (bem mais rápido).
        self.frases: dict[str, list[str]] = {}
        for k in sorted((k for k in self.exatos if len(k) >= 8 and " " in k.strip()), key=len, reverse=True):
            self.frases.setdefault(k.split(" ", 1)[0], []).append(k)

    def _troca_frases(self, s: str) -> str:
        if len(s) < 8:
            return s
        saida, i, n = [], 0, len(s)
        while i < n:
            achou = None
            if i == 0 or s[i - 1] == " " or not s[i].isalnum():
                palavra = s[i:].split(" ", 1)[0]
                for f in self.frases.get(palavra, ()):
                    fim = i + len(f)
                    colada_depois = f[-1].isalnum() and fim < n and s[fim].isalpha()
                    colada_antes = f[0].isalnum() and i > 0 and s[i - 1].isalpha()
                    if s.startswith(f, i) and not colada_depois and not colada_antes:
                        achou = f
                        break
                # frase começando com pontuação colada ("? This will…")
                if achou is None and not s[i].isalnum():
                    for f in self.frases.get(s[i], ()):
                        if s.startswith(f, i):
                            achou = f
                            break
            if achou:
                saida.append(self.exatos[achou])
                i += len(achou)
            else:
                saida.append(s[i])
                i += 1
        return "".join(saida)

    # ---------- modelos com variáveis ----------
    def _add_modelo(self, en: str, pt: str):
        tokens = []

        def troca(m):
            tok = m.group(0)
            tokens.append(tok)
            return "\x00"

        if "{{" in en:
            esqueleto = RE_VAR_TPL.sub(troca, en)
        else:
            esqueleto = en.replace("{}", "\x00")
            tokens = ["{}"] * en.count("{}")
        partes = esqueleto.split("\x00")
        estatico = "".join(partes)
        if len(LETRA.findall(estatico)) == 0 or len(estatico.strip()) < 3:
            return
        regex = ""
        for i, parte in enumerate(partes):
            regex += r"\s+".join(re.escape(p) for p in parte.split(" ")) if parte else ""
            if i < len(tokens):
                regex += "(.*?)" if "pluralize" in tokens[i] else "(.+?)"
        ancora = max(partes, key=len).strip().lower()
        self.modelos.append((ancora, re.compile("^" + regex + "$", re.S), pt, tokens))

    def _grupo(self, g: str) -> str:
        """Traduz o pedaço variável de um modelo (ex.: lista "a, b and c" vinda do Python).

        Nomes de perfis e outros dados do usuário normalmente não batem com o
        dicionário e ficam como estão.
        """
        if not g or len(g) > 400 or not LETRA.search(g) or self._profundidade > 2:
            return g
        self._profundidade += 1
        try:
            t = self.texto(g)
        finally:
            self._profundidade -= 1
        if t is None:
            return g
        return re.sub(r"(?<=\S) and (?=\S)", " e ", t)

    def _aplica_modelo(self, texto: str) -> str | None:
        baixo = texto.lower()
        for ancora, rx, pt, tokens in self.modelos:
            if ancora and ancora not in baixo:
                continue
            m = rx.match(texto)
            if not m:
                continue
            grupos = [self._grupo(g) for g in m.groups()]
            if tokens and tokens[0] == "{}":
                out, i = [], 0
                for pedaco in re.split(r"(\{\})", pt):
                    if pedaco == "{}":
                        out.append(grupos[i] if i < len(grupos) else "")
                        i += 1
                    else:
                        out.append(pedaco)
                return "".join(out)
            valores = {}
            for tok, g in zip(tokens, grupos, strict=False):
                valores.setdefault(tok, g)
            return RE_VAR_TPL.sub(lambda mm, v=valores: v.get(mm.group(0), mm.group(0)), pt)
        return None

    # ---------- texto ----------
    def texto(self, s: str, *, frases: bool = True) -> str | None:
        """Tradução de um texto já normalizado, ou None."""
        if not s or not LETRA.search(s):
            return None
        if s in self.exatos:
            return self.exatos[s]
        r = self._aplica_modelo(s)
        if r is not None:
            return r
        r = _data(s)
        if r is not None:
            return r
        # Fórmulas montadas com nomes de métricas: "(Likes + Comments) ÷ Views"
        if ("÷" in s or " + " in s) and re.fullmatch(r"[\w\s()+÷%.,-]+", s):
            partes = re.split(r"(\s*[()+÷]\s*)", s)
            trad = [self.exatos.get(p.strip(), p) if p.strip() else p for p in partes]
            if trad != partes:
                return "".join(trad)
        if RE_SEPARADORES.search(s):
            partes = RE_SEPARADORES.split(s)
            trad = [p if RE_SEPARADORES.fullmatch(p) else (self.texto(p, frases=frases) or p) for p in partes]
            if trad != partes:
                return "".join(trad)
        if frases and self.frases:
            novo = self._troca_frases(s)
            if novo != s:
                return novo
        return None

    def _no_texto(self, bruto: str) -> str:
        if not LETRA.search(bruto):
            return bruto
        n = _norm(bruto)
        t = self.texto(n)
        if t is None:
            return bruto
        ini = bruto[: len(bruto) - len(bruto.lstrip())]
        fim = bruto[len(bruto.rstrip()) :]
        return ini + html.escape(t, quote=False) + fim

    # ---------- JS ----------
    @staticmethod
    def _js_exibido(codigo: str, inicio: int) -> bool:
        """A palavra solta está num lugar em que é mostrada na tela?

        Sim: ``return 'Caption'``, ``cond ? 'Month' : 'Week'``, ``n + ' Posts'``.
        Não: ``{ tab: 'Drafts' }`` (estado), ``x = 'Drafts'`` (atribuição), argumentos.
        """
        antes = codigo[max(0, inicio - 60) : inicio]
        if re.search(r"(\breturn|\?|\+)\s*$", antes):
            return True
        # Rótulos em listas de opções: { value: 'scheduled', label: 'Scheduled' }
        if re.search(r"[\"']?\b(label|title|text|placeholder|message|tooltip)[\"']?\s*:\s*$", antes):
            return True
        if re.search(r"(?<!:):\s*$", antes):
            segmento = re.split(r"[{,;(\n]", antes)[-1]
            return "?" in segmento  # ":" de ternário, não de objeto
        return False

    def literais_js(self, codigo: str) -> str:
        def troca(m):
            aspas, conteudo = m.group(1), m.group(2)
            if not LETRA.search(conteudo) or "${" in conteudo:
                return m.group(0)
            antes = codigo[max(0, m.start() - 6) : m.start()]
            depois = codigo[m.end() : m.end() + 4]
            comparacao = re.search(r"[=!]=\s*$", antes) or re.match(r"\s*[=!]==?", depois)
            chave_objeto = re.match(r"\s*:(?!:)", depois) and re.search(r"[{,]\s*$", antes)
            indice = re.search(r"\[\s*$", antes) or re.search(r"\bcase\s+$", antes)
            if comparacao or chave_objeto or indice:
                return m.group(0)  # comparação, chave de objeto ou índice: não mexe
            n = _norm(conteudo)
            # Palavra solta em JS pode ser valor interno (aba, status): só traduz frases
            # (com espaço ou pontuação final) e palavras de botão/aviso conhecidas.
            palavra_solta = " " not in n and not n.endswith(("…", "...", "!", ".", "?")) and n not in JS_PALAVRAS
            if palavra_solta and not (n[:1].isupper() and self._js_exibido(codigo, m.start())):
                return m.group(0)
            t = self.exatos.get(n) or self._aplica_modelo(n)
            if not t:
                return m.group(0)
            t = t.replace("\\", "\\\\").replace(aspas, "\\" + aspas)
            return aspas + t + aspas

        return RE_LITERAL.sub(troca, codigo)

    # ---------- tags ----------
    def _tag(self, tag: str) -> str:
        if tag.startswith("</") or "=" not in tag:
            return tag
        if tag[:5].lower() == "<html":
            return re.sub(r'lang="en(?:-us)?"', 'lang="pt-BR"', tag)
        botao = bool(RE_INPUT_BOTAO.match(tag))

        def troca(m):
            nome = m.group(2).lower()
            valor = m.group(5)
            if nome in ATTRS_TEXTO or (botao and nome == "value"):
                t = self.texto(_norm(valor), frases=False)
                return m.group(0) if t is None else f'{m.group(1)}{m.group(2)}{m.group(3)}"{html.escape(t)}"'
            if nome.startswith((":", "@", "x-")):
                cru = html.unescape(valor)
                novo = self.literais_js(cru)
                if novo != cru:
                    esc = html.escape(novo, quote=False).replace('"', "&quot;")
                    return f'{m.group(1)}{m.group(2)}{m.group(3)}"{esc}"'
            return m.group(0)

        return RE_ATTR.sub(troca, tag)

    def _script(self, bloco: str) -> str:
        m = RE_SCRIPT.match(bloco)
        if not m:
            return bloco
        abre, corpo, fecha = m.groups()
        if re.search(r'\bsrc\s*=|type\s*=\s*"(?:text/template|module)"', abre, re.I):
            return bloco
        if re.search(r'type\s*=\s*"application/(?:ld\+)?json"', abre, re.I):
            try:
                novo = json.dumps(self.json(json.loads(corpo)), ensure_ascii=False)
                return abre + novo.replace("</", "<\\/") + fecha
            except ValueError:
                return bloco
        return abre + self.literais_js(corpo) + fecha

    def html(self, documento: str) -> str:
        saida = []
        pos = 0
        for m in RE_BLOCOS.finditer(documento):
            if m.start() > pos:
                saida.append(self._no_texto(documento[pos : m.start()]))
            bloco = m.group(0)
            baixo = bloco[:9].lower()
            if baixo.startswith("<script"):
                saida.append(self._script(bloco))
            elif baixo.startswith(("<textarea", "<pre", "<code")):
                # Conteúdo fica intacto (texto do usuário ou código); só a tag de abertura
                # é traduzida (placeholder, title…).
                fim_tag = bloco.find(">") + 1
                saida.append(self._tag(bloco[:fim_tag]) + bloco[fim_tag:])
            elif baixo.startswith(("<!--", "<style")):
                saida.append(bloco)
            else:
                saida.append(self._tag(bloco))
            pos = m.end()
        saida.append(self._no_texto(documento[pos:]))
        return "".join(saida)

    # ---------- JSON ----------
    def json(self, dado):
        if isinstance(dado, str):
            t = self.texto(_norm(dado), frases=False) if LETRA.search(dado) else None
            return t if t is not None else dado
        if isinstance(dado, list):
            return [self.json(x) for x in dado]
        if isinstance(dado, dict):
            return {k: self.json(v) for k, v in dado.items()}
        return dado


@lru_cache(maxsize=1)
def tradutor() -> Tradutor:
    try:
        dados = json.loads(ARQUIVO.read_text(encoding="utf-8"))
    except FileNotFoundError:
        dados = {}
    return Tradutor(dados)
