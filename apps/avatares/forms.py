from django import forms

from .models import LinkRoteado, SaudeAvatar

CLASSE = "form-input-styled"


class LinkForm(forms.ModelForm):
    class Meta:
        model = LinkRoteado
        fields = ["titulo", "destino", "codigo", "marketplace", "produto_catalogo_id", "na_bio", "ativo"]
        labels = {
            "titulo": "Nome do link",
            "destino": "Link de afiliado (destino final)",
            "codigo": "Código do link curto",
            "marketplace": "Marketplace",
            "produto_catalogo_id": "ID do produto no catálogo (Facebook/Instagram)",
            "na_bio": "Este é o link da bio",
            "ativo": "Ativo",
        }
        widgets = {
            "titulo": forms.TextInput(attrs={"class": CLASSE, "placeholder": "Ex.: Mop giratório"}),
            "destino": forms.URLInput(attrs={"class": CLASSE, "placeholder": "https://s.shopee.com.br/…"}),
            "codigo": forms.TextInput(attrs={"class": CLASSE, "placeholder": "gerado sozinho se ficar vazio"}),
            "marketplace": forms.Select(attrs={"class": CLASSE}),
            "produto_catalogo_id": forms.TextInput(attrs={"class": CLASSE, "placeholder": "Ex.: 7712345678901234"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["codigo"].required = False
        self.fields["marketplace"].required = False
        self.fields["marketplace"].help_text = "Deixe em “Outro” para detectar pelo endereço."

    def clean_codigo(self):
        codigo = (self.cleaned_data.get("codigo") or "").strip().lower()
        if codigo and LinkRoteado.objects.filter(codigo=codigo).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Esse código já está em uso. Escolha outro.")
        return codigo

    def clean_destino(self):
        destino = self.cleaned_data["destino"].strip()
        if not destino.lower().startswith(("http://", "https://")):
            raise forms.ValidationError("O destino precisa começar com http:// ou https://")
        return destino


class SaudeForm(forms.ModelForm):
    class Meta:
        model = SaudeAvatar
        fields = [
            "inicio_aquecimento",
            "estagio_manual",
            "saude_conta",
            "proxy_status",
            "proxy_host",
            "proxy_porta",
            "observacoes",
        ]
        labels = {
            "inicio_aquecimento": "Início do aquecimento",
            "estagio_manual": "Estágio",
            "saude_conta": "Saúde da conta",
            "proxy_status": "Status do proxy",
            "proxy_host": "Endereço do proxy (opcional, para o teste)",
            "proxy_porta": "Porta",
            "observacoes": "Observações",
        }
        widgets = {
            "inicio_aquecimento": forms.DateInput(attrs={"class": CLASSE, "type": "date"}, format="%Y-%m-%d"),
            "estagio_manual": forms.Select(attrs={"class": CLASSE}),
            "saude_conta": forms.Select(attrs={"class": CLASSE}),
            "proxy_status": forms.Select(attrs={"class": CLASSE}),
            "proxy_host": forms.TextInput(attrs={"class": CLASSE, "placeholder": "Ex.: br.proxy.exemplo.com"}),
            "proxy_porta": forms.NumberInput(
                attrs={"class": CLASSE, "placeholder": "Ex.: 8080", "min": 1, "max": 65535}
            ),
            "observacoes": forms.Textarea(attrs={"class": CLASSE, "rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["estagio_manual"].choices = [("", "Automático (pelos dias)")] + list(
            self.fields["estagio_manual"].choices
        )[1:]

    def clean_proxy_porta(self):
        porta = self.cleaned_data.get("proxy_porta")
        if porta is not None and not 1 <= porta <= 65535:
            raise forms.ValidationError("Porta entre 1 e 65535.")
        return porta
