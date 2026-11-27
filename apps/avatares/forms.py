from django import forms

from .models import LinkRoteado, RotinaAquecimento, SaudeAvatar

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


class RotinaAquecimentoForm(forms.ModelForm):
    dias_semana = forms.MultipleChoiceField(
        label="Dias da semana",
        choices=[(0, "Seg"), (1, "Ter"), (2, "Qua"), (3, "Qui"), (4, "Sex"), (5, "Sáb"), (6, "Dom")],
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    class Meta:
        model = RotinaAquecimento
        fields = [
            "ativo",
            "adspower_perfil_id",
            "dias_semana",
            "horario_inicio",
            "sessoes_por_dia",
            "intervalo_sessoes_min",
            "scroll_min_segundos",
            "scroll_max_segundos",
            "curtidas_minimas",
            "curtidas_maximas",
            "watch_min_segundos",
            "watch_max_segundos",
            "pausa_min_segundos",
            "pausa_max_segundos",
        ]
        labels = {
            "ativo": "Rotina ativa",
            "adspower_perfil_id": "ID do perfil no AdsPower",
            "horario_inicio": "Primeira sessão",
            "sessoes_por_dia": "Sessões por dia",
            "intervalo_sessoes_min": "Intervalo entre sessões (min)",
            "scroll_min_segundos": "Mínimo (s)",
            "scroll_max_segundos": "Máximo (s)",
            "curtidas_minimas": "Mínimo",
            "curtidas_maximas": "Máximo",
            "watch_min_segundos": "Mínimo (s)",
            "watch_max_segundos": "Máximo (s)",
            "pausa_min_segundos": "Mínimo (s)",
            "pausa_max_segundos": "Máximo (s)",
        }
        widgets = {
            "ativo": forms.CheckboxInput(attrs={"class": "h-4 w-4 accent-orange-500"}),
            "adspower_perfil_id": forms.TextInput(attrs={"class": CLASSE, "placeholder": "Ex.: k16x8abc"}),
            "horario_inicio": forms.TimeInput(attrs={"class": CLASSE, "type": "time"}, format="%H:%M"),
            "sessoes_por_dia": forms.NumberInput(attrs={"class": CLASSE, "min": 1, "max": 12}),
            "intervalo_sessoes_min": forms.NumberInput(attrs={"class": CLASSE, "min": 15, "max": 1440}),
            "scroll_min_segundos": forms.NumberInput(attrs={"class": CLASSE, "min": 5, "max": 600}),
            "scroll_max_segundos": forms.NumberInput(attrs={"class": CLASSE, "min": 5, "max": 600}),
            "curtidas_minimas": forms.NumberInput(attrs={"class": CLASSE, "min": 0, "max": 50}),
            "curtidas_maximas": forms.NumberInput(attrs={"class": CLASSE, "min": 0, "max": 50}),
            "watch_min_segundos": forms.NumberInput(attrs={"class": CLASSE, "min": 0, "max": 600}),
            "watch_max_segundos": forms.NumberInput(attrs={"class": CLASSE, "min": 0, "max": 600}),
            "pausa_min_segundos": forms.NumberInput(attrs={"class": CLASSE, "min": 1, "max": 120}),
            "pausa_max_segundos": forms.NumberInput(attrs={"class": CLASSE, "min": 1, "max": 120}),
        }

    def clean_dias_semana(self):
        return [int(dia) for dia in self.cleaned_data["dias_semana"]]

    def clean(self):
        dados = super().clean()
        for menor, maior, nome in (
            ("scroll_min_segundos", "scroll_max_segundos", "scroll"),
            ("curtidas_minimas", "curtidas_maximas", "curtidas"),
            ("watch_min_segundos", "watch_max_segundos", "watch-time"),
            ("pausa_min_segundos", "pausa_max_segundos", "pausa"),
        ):
            if dados.get(menor) is not None and dados.get(maior) is not None and dados[menor] > dados[maior]:
                self.add_error(maior, f"O máximo de {nome} deve ser maior ou igual ao mínimo.")

        if dados.get("ativo") and not (dados.get("adspower_perfil_id") or "").strip():
            self.add_error("adspower_perfil_id", "Informe o ID do AdsPower para ativar a rotina.")
        if dados.get("ativo") and not dados.get("dias_semana"):
            self.add_error("dias_semana", "Selecione ao menos um dia para ativar a rotina.")

        inicio = dados.get("horario_inicio")
        sessoes = dados.get("sessoes_por_dia")
        intervalo = dados.get("intervalo_sessoes_min")
        if inicio and sessoes and intervalo:
            minuto_final = inicio.hour * 60 + inicio.minute + (sessoes - 1) * intervalo
            if minuto_final >= 24 * 60:
                self.add_error("intervalo_sessoes_min", "As sessões precisam terminar antes da meia-noite.")
        return dados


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
