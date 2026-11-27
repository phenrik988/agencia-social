"""Mantém os perfis de EXEMPLO longe das APIs reais.

Os perfis criados por ``manage.py demo_avatares`` têm ``account_platform_id``
começando com ``demo-`` e não têm token. Sem esta proteção, o worker tentaria
checar a saúde deles, coletar métricas, ler a caixa de entrada e publicar,
chamando as APIs de verdade (TikTok, Instagram, YouTube) e marcando os
exemplos como "erro".

Em vez de mexer no código original do BrightBean em vários lugares, aqui
envolvemos as funções de entrada do worker. Aplicado em ``AvataresConfig.ready``.
"""

import functools
import logging

logger = logging.getLogger(__name__)

PREFIXO_DEMO = "demo-"


def eh_demo(conta) -> bool:
    return bool(conta and (getattr(conta, "account_platform_id", "") or "").startswith(PREFIXO_DEMO))


def _conta_por_id(account_id):
    from apps.social_accounts.models import SocialAccount

    return SocialAccount.objects.filter(id=account_id).only("id", "account_platform_id").first()


def _pular_se_demo(func, *, retorno=None, pega_conta):
    @functools.wraps(func)
    def envolvida(*args, **kwargs):
        if eh_demo(pega_conta(*args, **kwargs)):
            return retorno
        return func(*args, **kwargs)

    envolvida.__demo_guard__ = True
    return envolvida


def aplicar():
    from apps.analytics import tasks as analytics_tasks
    from apps.inbox.tasks import InboxSyncEngine
    from apps.publisher.engine import PublishEngine
    from apps.social_accounts import tasks as social_tasks
    from apps.social_accounts import youtube_compliance

    if getattr(social_tasks._check_social_account_health, "__demo_guard__", False):
        return  # já aplicado

    # Checagem de saúde da conexão
    social_tasks._check_social_account_health = _pular_se_demo(
        social_tasks._check_social_account_health,
        pega_conta=lambda account_id, *a, **k: _conta_por_id(account_id),
    )
    youtube_compliance.check_connection = _pular_se_demo(
        youtube_compliance.check_connection,
        pega_conta=lambda account, *a, **k: account,
    )

    # Coleta de métricas (cron de hora em hora e backfill ao conectar)
    analytics_tasks._sync_one_account = _pular_se_demo(
        analytics_tasks._sync_one_account, retorno=(0, 0, 0), pega_conta=lambda account, *a, **k: account
    )
    analytics_tasks._sync_account_metrics = _pular_se_demo(
        analytics_tasks._sync_account_metrics, pega_conta=lambda account, *a, **k: account
    )
    analytics_tasks._sync_account_posts = _pular_se_demo(
        analytics_tasks._sync_account_posts, retorno=(0, 0, 0), pega_conta=lambda account, *a, **k: account
    )
    # O backfill (ao conectar) monta o provedor primeiro; se falhar, ele só registra
    # um aviso no log e sai, sem marcar erro na conta.
    original_provider = analytics_tasks._analytics_provider_and_token

    @functools.wraps(original_provider)
    def provider_sem_demo(account):
        if eh_demo(account):
            raise RuntimeError("perfil de exemplo: sem acesso à API")
        return original_provider(account)

    analytics_tasks._analytics_provider_and_token = provider_sem_demo

    # Caixa de entrada (comentários e DMs)
    InboxSyncEngine._sync_account = _pular_se_demo(
        InboxSyncEngine._sync_account, pega_conta=lambda self, account, *a, **k: account
    )

    # Publicação: posts agendados de perfis de exemplo nunca são enviados
    original_due = PublishEngine._get_due_platform_posts

    @functools.wraps(original_due)
    def due_sem_demo(self):
        return [pp for pp in original_due(self) if not eh_demo(pp.social_account)]

    PublishEngine._get_due_platform_posts = due_sem_demo
