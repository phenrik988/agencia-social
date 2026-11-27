"""Trava de segurança: posts com link não saem de avatares que ainda não podem postar links.

Um avatar só pode publicar post com link (na legenda ou no primeiro comentário)
quando está no estágio "Maduro" e com a conta "Ativa". Fora disso, o post agendado
falha com uma mensagem clara em vez de ser enviado para a rede.

A checagem fica na porta de saída do worker (``PublishEngine._publish_platform_post``),
que é por onde passam o agendado, o "publicar agora" e as novas tentativas. Assim
nada escapa da trava, sem mexer no código original do BrightBean.
"""

import functools
import logging

logger = logging.getLogger(__name__)


def motivo_trava(platform_post) -> str:
    """Retorna o motivo da trava para este post, ou vazio se ele pode sair."""
    from .models import saude_do_avatar, tem_link

    if not tem_link(platform_post.effective_caption, platform_post.effective_first_comment):
        return ""
    return saude_do_avatar(platform_post.post.workspace).motivo_trava_links


def mensagem_trava(motivo: str) -> str:
    return (
        f"Bloqueado pela trava de segurança: este post tem link e o avatar ainda não pode postar links "
        f"({motivo}). Tire o link ou ajuste em Saúde e aquecimento."
    )


def aplicar():
    from apps.publisher.engine import PublishEngine

    original = PublishEngine._publish_platform_post
    if getattr(original, "__trava_links__", False):
        return

    @functools.wraps(original)
    def publicar_com_trava(self, platform_post, *args, **kwargs):
        try:
            motivo = motivo_trava(platform_post)
        except Exception:  # a trava nunca pode derrubar o worker
            logger.exception("Falha ao checar a trava de links do post %s", platform_post.id)
            motivo = ""
        if motivo:
            msg = mensagem_trava(motivo)
            logger.info("Post %s bloqueado pela trava de links: %s", platform_post.id, motivo)
            self._fail_permanently(platform_post, msg, user_message=msg, reason="trava-links")
            return {"success": False, "error": msg}
        return original(self, platform_post, *args, **kwargs)

    publicar_com_trava.__trava_links__ = True
    PublishEngine._publish_platform_post = publicar_com_trava
