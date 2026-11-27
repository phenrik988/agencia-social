"""Leitura segura de planilhas CSV/XLSX e formulário de um lote."""

import csv
import unicodedata
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from django import forms

from apps.social_accounts.models import SocialAccount

from .models import LoteProducao

MAX_PLANILHA_BYTES = 5 * 1024 * 1024
MAX_ROTEIROS = 200
MAX_ROTEIRO_CARACTERES = 20_000
CLASSE = "form-input-styled"


def _cabecalho(valor):
    texto = unicodedata.normalize("NFKD", str(valor or "")).encode("ascii", "ignore").decode()
    return texto.strip().lower()


def _celula(valores, indice):
    return str(valores[indice] or "").strip() if indice is not None and indice < len(valores) else ""


def _linhas(linhas, indice_titulo, indice_roteiro, indice_prompt):
    roteiros = []
    for numero, linha in enumerate(linhas, start=2):
        valores = list(linha)
        titulo = _celula(valores, indice_titulo)
        roteiro = _celula(valores, indice_roteiro)
        prompt = _celula(valores, indice_prompt)
        if not roteiro and not titulo and not any(valor not in (None, "") for valor in valores):
            continue
        if not roteiro:
            raise forms.ValidationError(f"A linha {numero} não tem roteiro.")
        if len(roteiro) > MAX_ROTEIRO_CARACTERES:
            raise forms.ValidationError(f"O roteiro da linha {numero} passa de {MAX_ROTEIRO_CARACTERES} caracteres.")
        roteiros.append(
            {
                "linha": numero,
                "titulo": titulo or f"Vídeo {numero - 1}",
                "roteiro": roteiro,
                "prompt_imagem": prompt,
            }
        )
        if len(roteiros) > MAX_ROTEIROS:
            raise forms.ValidationError(f"Cada lote aceita no máximo {MAX_ROTEIROS} roteiros.")
    if not roteiros:
        raise forms.ValidationError("A planilha não tem nenhum roteiro preenchido.")
    return roteiros


def _indices(cabecalhos):
    normalizados = [_cabecalho(valor) for valor in cabecalhos]
    if "roteiro" not in normalizados:
        raise forms.ValidationError("A primeira linha precisa ter a coluna 'roteiro'. A coluna 'titulo' é opcional.")
    return (
        normalizados.index("titulo") if "titulo" in normalizados else None,
        normalizados.index("roteiro"),
        normalizados.index("prompt_imagem") if "prompt_imagem" in normalizados else None,
    )


def _ler_csv(arquivo):
    try:
        conteudo = arquivo.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise forms.ValidationError("Salve o CSV com codificação UTF-8.") from exc
    try:
        dialecto = csv.Sniffer().sniff(conteudo[:4096], delimiters=",;\t")
    except csv.Error:
        dialecto = csv.excel
    linhas = list(csv.reader(StringIO(conteudo), dialect=dialecto))
    if not linhas:
        raise forms.ValidationError("A planilha está vazia.")
    titulo, roteiro, prompt = _indices(linhas[0])
    return _linhas(linhas[1:], titulo, roteiro, prompt)


def _ler_xlsx(arquivo):
    from openpyxl import load_workbook

    planilha = None
    try:
        conteudo = arquivo.read()
        with ZipFile(BytesIO(conteudo)) as pacote:
            if sum(info.file_size for info in pacote.infolist()) > 50 * 1024 * 1024:
                raise forms.ValidationError("O conteúdo descompactado do XLSX passa de 50 MB.")
        planilha = load_workbook(BytesIO(conteudo), read_only=True, data_only=True)
        aba = planilha.active
        linhas = aba.iter_rows(values_only=True)
        cabecalhos = next(linhas, None)
        if cabecalhos is None:
            raise forms.ValidationError("A planilha está vazia.")
        titulo, roteiro, prompt = _indices(cabecalhos)
        return _linhas(linhas, titulo, roteiro, prompt)
    except forms.ValidationError:
        raise
    except Exception as exc:
        raise forms.ValidationError("Não foi possível ler o XLSX. Salve novamente como Excel (.xlsx).") from exc
    finally:
        if planilha is not None:
            planilha.close()


def ler_planilha(arquivo):
    """Devolve até 200 roteiros; não executa fórmulas nem preserva HTML da planilha."""
    if arquivo.size > MAX_PLANILHA_BYTES:
        raise forms.ValidationError("A planilha deve ter no máximo 5 MB.")
    extensao = Path(arquivo.name).suffix.lower()
    if extensao not in (".csv", ".xlsx"):
        raise forms.ValidationError("Use uma planilha .xlsx ou .csv.")
    arquivo.seek(0)
    return _ler_csv(arquivo) if extensao == ".csv" else _ler_xlsx(arquivo)


class LoteProducaoForm(forms.ModelForm):
    class Meta:
        model = LoteProducao
        fields = ["perfil", "planilha", "voz", "estilo", "avatar", "prompt_imagem"]
        labels = {
            "perfil": "Perfil de destino",
            "planilha": "Planilha de roteiros",
            "voz": "Voz da IA",
            "estilo": "Estilo visual",
            "avatar": "Avatar da IA",
            "prompt_imagem": "Prompt de imagem base",
        }
        widgets = {
            "perfil": forms.Select(attrs={"class": CLASSE}),
            "planilha": forms.FileInput(attrs={"class": CLASSE, "accept": ".xlsx,.csv"}),
            "voz": forms.TextInput(attrs={"class": CLASSE, "placeholder": "Ex.: pt-BR-FranciscaNeural"}),
            "estilo": forms.TextInput(attrs={"class": CLASSE, "placeholder": "Ex.: UGC natural, luz suave"}),
            "avatar": forms.TextInput(attrs={"class": CLASSE, "placeholder": "ID ou nome do avatar no servidor GPU"}),
            "prompt_imagem": forms.Textarea(
                attrs={
                    "class": CLASSE,
                    "rows": 3,
                    "placeholder": "Ex.: vertical 9:16, cenário doméstico, iluminação natural",
                }
            ),
        }

    def __init__(self, *args, workspace, **kwargs):
        super().__init__(*args, **kwargs)
        self.workspace = workspace
        self.fields["perfil"].queryset = SocialAccount.objects.filter(workspace=workspace).order_by(
            "platform", "account_name"
        )
        self.roteiros = []

    def clean_planilha(self):
        arquivo = self.cleaned_data["planilha"]
        self.roteiros = ler_planilha(arquivo)
        arquivo.seek(0)
        return arquivo

    def clean(self):
        dados = super().clean()
        perfil = dados.get("perfil")
        if perfil and perfil.workspace_id != self.workspace.id:
            self.add_error("perfil", "Esse perfil não pertence ao avatar selecionado.")
        return dados
