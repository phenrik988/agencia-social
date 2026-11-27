"""Dados próprios do fork, ligados a cada avatar (Workspace) e perfil social.

- ``SaudeAvatar``: estágio de aquecimento, saúde da conta e status do proxy.
- ``RotinaAquecimento``: agenda e comportamento automatizado de um perfil social.
- ``LinkRoteado``: link curto da bio (``/l/<codigo>``) que aponta para o link de
  afiliado final. Trocar o destino não muda o link que está na bio.
- ``TrocaDestino``: histórico de cada troca de destino.

Nenhum modelo original do BrightBean é alterado.
"""

import re
import secrets
import string
import uuid
from datetime import date, time, timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone

# Dias de aquecimento até cada estágio (contados a partir de ``inicio_aquecimento``)
DIAS_AQUECENDO = 7
DIAS_MADURO = 21


def dias_uteis():
    """Segunda a sexta; o JSON usa o mesmo número de ``date.weekday()``."""
    return [0, 1, 2, 3, 4]


class RotinaAquecimento(models.Model):
    perfil = models.OneToOneField(
        "social_accounts.SocialAccount", on_delete=models.CASCADE, related_name="rotina_aquecimento"
    )
    ativo = models.BooleanField(default=False)
    adspower_perfil_id = models.CharField(max_length=128, blank=True, default="")
    dias_semana = models.JSONField(default=dias_uteis, blank=True)
    horario_inicio = models.TimeField(default=time(9, 0))
    sessoes_por_dia = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(12)]
    )
    intervalo_sessoes_min = models.PositiveSmallIntegerField(
        default=180, validators=[MinValueValidator(15), MaxValueValidator(1440)]
    )
    scroll_min_segundos = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(5), MaxValueValidator(600)]
    )
    scroll_max_segundos = models.PositiveSmallIntegerField(
        default=90, validators=[MinValueValidator(5), MaxValueValidator(600)]
    )
    curtidas_minimas = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(50)])
    curtidas_maximas = models.PositiveSmallIntegerField(default=2, validators=[MaxValueValidator(50)])
    watch_min_segundos = models.PositiveSmallIntegerField(
        default=5, validators=[MinValueValidator(0), MaxValueValidator(600)]
    )
    watch_max_segundos = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(0), MaxValueValidator(600)]
    )
    pausa_min_segundos = models.PositiveSmallIntegerField(
        default=2, validators=[MinValueValidator(1), MaxValueValidator(120)]
    )
    pausa_max_segundos = models.PositiveSmallIntegerField(
        default=6, validators=[MinValueValidator(1), MaxValueValidator(120)]
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "rotina de aquecimento"
        verbose_name_plural = "rotinas de aquecimento"

    def __str__(self):
        return f"Aquecimento de {self.perfil}"


class Estagio(models.TextChoices):
    NOVO = "novo", "Novo"
    AQUECENDO = "aquecendo", "Aquecendo"
    MADURO = "maduro", "Maduro"


class SaudeConta(models.TextChoices):
    ATIVA = "ativa", "Ativa"
    CHECKPOINT = "checkpoint", "Checkpoint"
    BANIDA = "banida", "Banida"


class StatusProxy(models.TextChoices):
    OK = "ok", "Conectado"
    INSTAVEL = "instavel", "Instável"
    SEM_CONEXAO = "sem_conexao", "Sem conexão"
    NAO_USA = "nao_usa", "Não usa proxy"


# Cor de cada estado nos cards (verde / amarelo / vermelho / cinza)
COR_SAUDE = {SaudeConta.ATIVA: "verde", SaudeConta.CHECKPOINT: "amarelo", SaudeConta.BANIDA: "vermelho"}
COR_PROXY = {
    StatusProxy.OK: "verde",
    StatusProxy.INSTAVEL: "amarelo",
    StatusProxy.SEM_CONEXAO: "vermelho",
    StatusProxy.NAO_USA: "cinza",
}


class SaudeAvatar(models.Model):
    workspace = models.OneToOneField("workspaces.Workspace", on_delete=models.CASCADE, related_name="saude_avatar")
    inicio_aquecimento = models.DateField(default=date.today)
    estagio_manual = models.CharField(
        max_length=20,
        choices=Estagio.choices,
        blank=True,
        default="",
        help_text="Vazio = estágio calculado pelos dias desde o início do aquecimento.",
    )
    saude_conta = models.CharField(max_length=20, choices=SaudeConta.choices, default=SaudeConta.ATIVA)
    proxy_status = models.CharField(max_length=20, choices=StatusProxy.choices, default=StatusProxy.NAO_USA)
    proxy_host = models.CharField(max_length=255, blank=True, default="")
    proxy_porta = models.PositiveIntegerField(blank=True, null=True)
    proxy_latencia_ms = models.PositiveIntegerField(blank=True, null=True)
    proxy_verificado_em = models.DateTimeField(blank=True, null=True)
    observacoes = models.TextField(blank=True, default="")
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "saúde do avatar"
        verbose_name_plural = "saúde dos avatares"

    def __str__(self):
        return f"Saúde de {self.workspace_id}"

    # --- Aquecimento -------------------------------------------------

    @property
    def dias_aquecimento(self) -> int:
        return max((timezone.localdate() - self.inicio_aquecimento).days, 0)

    @property
    def estagio(self) -> str:
        if self.estagio_manual:
            return self.estagio_manual
        dias = self.dias_aquecimento
        if dias >= DIAS_MADURO:
            return Estagio.MADURO
        if dias >= DIAS_AQUECENDO:
            return Estagio.AQUECENDO
        return Estagio.NOVO

    @property
    def estagio_label(self) -> str:
        return Estagio(self.estagio).label

    @property
    def progresso_pct(self) -> int:
        if self.estagio == Estagio.MADURO:
            return 100
        return min(int(self.dias_aquecimento / DIAS_MADURO * 100), 99)

    @property
    def maduro_em(self) -> date:
        return self.inicio_aquecimento + timedelta(days=DIAS_MADURO)

    # --- Trava de links ----------------------------------------------

    @property
    def motivo_trava_links(self) -> str:
        """Texto explicando por que links estão travados; vazio = liberados."""
        if self.saude_conta == SaudeConta.BANIDA:
            return "conta banida"
        if self.saude_conta == SaudeConta.CHECKPOINT:
            return "conta em checkpoint"
        if self.estagio != Estagio.MADURO:
            return f"avatar em aquecimento ({self.estagio_label.lower()}, dia {self.dias_aquecimento} de {DIAS_MADURO})"
        return ""

    @property
    def links_liberados(self) -> bool:
        return not self.motivo_trava_links

    # --- Cores dos cards ---------------------------------------------

    @property
    def cor_saude(self) -> str:
        return COR_SAUDE.get(self.saude_conta, "cinza")

    @property
    def cor_proxy(self) -> str:
        return COR_PROXY.get(self.proxy_status, "cinza")


def saude_do_avatar(workspace) -> SaudeAvatar:
    """Retorna a ficha de saúde do avatar; se ainda não existe, uma padrão (não salva)
    com o aquecimento contado a partir da criação do avatar."""
    try:
        return workspace.saude_avatar
    except SaudeAvatar.DoesNotExist:
        inicio = timezone.localdate(workspace.created_at) if getattr(workspace, "created_at", None) else date.today()
        return SaudeAvatar(workspace=workspace, inicio_aquecimento=inicio)


# --- Links roteados ----------------------------------------------------

_ALFABETO = string.ascii_lowercase + string.digits


def gerar_codigo(tamanho: int = 7) -> str:
    return "".join(secrets.choice(_ALFABETO) for _ in range(tamanho))


class Marketplace(models.TextChoices):
    SHOPEE = "shopee", "Shopee"
    MERCADO_LIVRE = "mercado_livre", "Mercado Livre"
    AMAZON = "amazon", "Amazon"
    ALIEXPRESS = "aliexpress", "AliExpress"
    TIKTOK_SHOP = "tiktok_shop", "TikTok Shop"
    MAGALU = "magalu", "Magalu"
    OUTRO = "outro", "Outro"


_DOMINIOS = [
    (("shopee.", "shope.ee"), Marketplace.SHOPEE),
    (("mercadolivre.", "mercadolibre.", "meli.la", "mlb.", "mercadolivre"), Marketplace.MERCADO_LIVRE),
    (("amazon.", "amzn."), Marketplace.AMAZON),
    (("aliexpress.", "a.aliexpress", "s.click.aliexpress"), Marketplace.ALIEXPRESS),
    (("tiktok.com", "vt.tiktok"), Marketplace.TIKTOK_SHOP),
    (("magazineluiza.", "magalu.", "magazinevoce."), Marketplace.MAGALU),
]


def detectar_marketplace(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for pedacos, mkt in _DOMINIOS:
        if any(p in host for p in pedacos):
            return mkt
    return Marketplace.OUTRO


codigo_validator = RegexValidator(r"^[a-z0-9][a-z0-9-]{1,39}$", "Use de 2 a 40 letras minúsculas, números ou hífen.")
catalogo_validator = RegexValidator(
    r"^[A-Za-z0-9_.:-]{1,100}$", "Use só letras, números, ponto, hífen, dois-pontos ou sublinhado."
)


class LinkRoteado(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE, related_name="links_roteados")
    codigo = models.CharField(max_length=40, unique=True, validators=[codigo_validator])
    titulo = models.CharField(max_length=120)
    destino = models.URLField(max_length=2000)
    marketplace = models.CharField(max_length=20, choices=Marketplace.choices, default=Marketplace.OUTRO)
    produto_catalogo_id = models.CharField(
        max_length=100,
        blank=True,
        default="",
        validators=[catalogo_validator],
        help_text="ID do produto no catálogo do Facebook/Instagram (Commerce Manager).",
    )
    na_bio = models.BooleanField(default=False, help_text="É o link que está na bio do avatar.")
    ativo = models.BooleanField(default=True)
    cliques = models.PositiveIntegerField(default=0)
    ultimo_clique_em = models.DateTimeField(blank=True, null=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-na_bio", "titulo"]
        verbose_name = "link roteado"
        verbose_name_plural = "links roteados"

    def __str__(self):
        return f"/l/{self.codigo} → {self.destino}"

    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = gerar_codigo()
            while LinkRoteado.objects.filter(codigo=self.codigo).exists():
                self.codigo = gerar_codigo()
        if not self.marketplace or self.marketplace == Marketplace.OUTRO:
            self.marketplace = detectar_marketplace(self.destino)
        super().save(*args, **kwargs)
        if self.na_bio:
            # só um link da bio por avatar
            LinkRoteado.objects.filter(workspace_id=self.workspace_id, na_bio=True).exclude(pk=self.pk).update(
                na_bio=False
            )

    @property
    def destino_curto(self) -> str:
        p = urlparse(self.destino)
        return (p.hostname or "") + (p.path if len(p.path) <= 32 else p.path[:31] + "…")


class TrocaDestino(models.Model):
    link = models.ForeignKey(LinkRoteado, on_delete=models.CASCADE, related_name="trocas")
    destino_antigo = models.URLField(max_length=2000)
    destino_novo = models.URLField(max_length=2000)
    trocado_em = models.DateTimeField(auto_now_add=True)
    trocado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-trocado_em"]


# --- Detecção de link em legenda -------------------------------------------

RE_LINK = re.compile(
    r"(?:https?://|www\.)\S+"
    r"|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|ly|to|ee|la|link|shop|me|io|co|app|br)(?:\.br)?/\S*",
    re.IGNORECASE,
)


def tem_link(*textos) -> bool:
    return any(t and RE_LINK.search(t) for t in textos)
