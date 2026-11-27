"""Script de tradução no navegador (para textos que o JavaScript escreve na hora).

O servidor já entrega o HTML traduzido; este script cobre o que o Alpine.js monta
depois que a página abre (ex.: "Month" gerado a partir do valor interno "month").
Só troca textos que batem exatamente com o dicionário e nunca mexe em campos
editáveis, textarea, pre ou code.
"""

import hashlib
import json
from functools import lru_cache

from django.http import HttpResponse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET

from .tradutor import tradutor

JS = """(function () {
  var D = %s;
  var PULAR = /^(SCRIPT|STYLE|TEXTAREA|PRE|CODE|INPUT)$/;
  function traduz(no) {
    var pai = no.parentElement;
    if (!pai || PULAR.test(pai.tagName) || pai.closest('[contenteditable=""],[contenteditable="true"],[data-sem-traducao]')) return;
    var bruto = no.nodeValue, t = bruto.trim();
    if (!t || t.length > 160) return;
    var v = D[t.replace(/\\s+/g, ' ')];
    if (v !== undefined && v !== t) no.nodeValue = bruto.replace(t, v);
  }
  function percorre(raiz) {
    if (raiz.nodeType === 3) { traduz(raiz); return; }
    if (raiz.nodeType !== 1) return;
    var w = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) traduz(n);
  }
  new MutationObserver(function (lista) {
    lista.forEach(function (m) {
      if (m.type === 'characterData') traduz(m.target);
      else m.addedNodes.forEach(percorre);
    });
  }).observe(document.documentElement, { subtree: true, childList: true, characterData: true });
  percorre(document.body);
})();
"""


@lru_cache(maxsize=1)
def _conteudo():
    t = tradutor()
    curtos = {k: v for k, v in t.exatos.items() if len(k) <= 160}
    corpo = JS % json.dumps(curtos, ensure_ascii=False, separators=(",", ":"))
    return corpo, hashlib.md5(corpo.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]


def versao() -> str:
    return _conteudo()[1]


@require_GET
@cache_control(public=True, max_age=86400)
def script(request):
    corpo, _ = _conteudo()
    return HttpResponse(corpo, content_type="application/javascript; charset=utf-8")
