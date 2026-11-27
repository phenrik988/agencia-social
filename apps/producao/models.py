"""Lotes, etapas e vídeos produzidos por uma GPU externa."""

import secrets
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models
from django.utils import timezone


def gerar_webhook_secret():
    return secrets.token_urlsafe(32)


class LoteProducao(models.Model):
    class Status(models.TextChoices):
        RASCUNHO = "rascunho", "Configuração pendente"
        PREPARANDO = "preparando", "Preparando job"
        LIGANDO_GPU = "ligando_gpu", "Ligando GPU"
        PROCESSANDO = "processando", "Processando"
        CONCLUIDO = "concluido", "Concluído"
        CONCLUIDO_COM_ERROS = "concluido_com_erros", "Concluído com erros"
        FALHOU = "falhou", "Falhou"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE, related_name="lotes_producao")
    perfil = models.ForeignKey("social_accounts.SocialAccount", on_delete=models.CASCADE, related_name="lotes_producao")
    planilha = models.FileField(upload_to="producao/planilhas/%Y/%m/")
    nome_planilha = models.CharField(max_length=255)
    voz = models.CharField(max_length=120)
    estilo = models.CharField(max_length=120)
    avatar = models.CharField(max_length=120)
    prompt_imagem = models.TextField(blank=True, default="")
    job_config = models.FileField(upload_to="producao/jobs/%Y/%m/", blank=True)
    job_config_sha256 = models.CharField(max_length=64, blank=True, default="")
    webhook_secret = models.CharField(max_length=128, default=gerar_webhook_secret, editable=False)
    gpu_instance_id = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.RASCUNHO)
    erro = models.TextField(blank=True, default="")
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="lotes_producao"
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    enviado_em = models.DateTimeField(null=True, blank=True)
    concluido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "lote de produção"
        verbose_name_plural = "lotes de produção"

    def __str__(self):
        return f"{self.nome_planilha} · {self.perfil.account_name}"

    def atualizar_status(self):
        estados = list(self.itens.values_list("status", flat=True))
        ativos = {
            ItemProducao.Status.PENDENTE,
            ItemProducao.Status.AGUARDANDO,
            ItemProducao.Status.RENDERIZANDO,
            ItemProducao.Status.RENDERIZADO,
        }
        if not estados or any(estado in ativos for estado in estados):
            status = self.Status.PROCESSANDO
        elif all(estado == ItemProducao.Status.ENTREGUE for estado in estados):
            status = self.Status.CONCLUIDO
        elif all(estado == ItemProducao.Status.FALHOU for estado in estados):
            status = self.Status.FALHOU
        else:
            status = self.Status.CONCLUIDO_COM_ERROS
        terminal = status in (self.Status.CONCLUIDO, self.Status.CONCLUIDO_COM_ERROS, self.Status.FALHOU)
        self.status = status
        self.concluido_em = timezone.now() if terminal else None
        self.save(update_fields=["status", "concluido_em", "atualizado_em"])


class ItemProducao(models.Model):
    class Status(models.TextChoices):
        PENDENTE = "pendente", "Pendente"
        AGUARDANDO = "aguardando", "Aguardando GPU"
        RENDERIZANDO = "renderizando", "Renderizando"
        RENDERIZADO = "renderizado", "Renderizado; enviando"
        ENTREGUE = "entregue", "Disponível"
        FALHOU = "falhou", "Falhou"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lote = models.ForeignKey(LoteProducao, on_delete=models.CASCADE, related_name="itens")
    linha = models.PositiveIntegerField()
    titulo = models.CharField(max_length=255)
    roteiro = models.TextField()
    prompt_imagem = models.TextField(blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDENTE)
    progresso = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    upload = models.OneToOneField(
        "media_library.PendingUpload", on_delete=models.SET_NULL, null=True, blank=True, related_name="item_producao"
    )
    media_asset = models.OneToOneField(
        "media_library.MediaAsset", on_delete=models.SET_NULL, null=True, blank=True, related_name="item_producao"
    )
    erro = models.TextField(blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    enviado_em = models.DateTimeField(null=True, blank=True)
    concluido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["linha"]
        constraints = [models.UniqueConstraint(fields=["lote", "linha"], name="producao_item_lote_linha_unico")]
        verbose_name = "item de produção"
        verbose_name_plural = "itens de produção"

    def __str__(self):
        return self.titulo
