"""Cria ou apaga avatares de EXEMPLO com métricas fictícias.

    python manage.py demo_avatares            # cria (apaga os exemplos antigos antes)
    python manage.py demo_avatares --apagar   # só apaga

Tudo o que é de exemplo tem o nome terminado em "(exemplo)" e os perfis têm
account_platform_id começando com "demo-". Nada disso conversa com as redes.
"""

import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.analytics.models import AccountInsightsSnapshot, PostInsightsSnapshot
from apps.composer.models import PlatformPost, Post
from apps.members.models import OrgMembership, WorkspaceMembership
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace

from ...models import LinkRoteado, SaudeAvatar, TrocaDestino

SUFIXO = " (exemplo)"
DIAS_HISTORICO = 90

AVATARES = [
    {
        "nome": "Ana Fitness",
        "cor": "#E4405F",
        "descricao": "Treinos rápidos em casa, tom motivador, público 25–40",
        "perfis": [
            ("instagram", "anafitness", 48200, "connected"),
            ("tiktok", "ana.fit", 132500, "connected"),
            ("youtube", "AnaFitnessBR", 9100, "token_expiring"),
        ],
        "saude": {"dias": 64, "conta": "ativa", "proxy": "ok", "ms": 180},
        "links": [
            ("Kit elásticos de treino", "https://shopee.com.br/exemplo-kit-elasticos-i.000.111", True, "", 1284),
            ("Garrafa térmica 1L", "https://www.amazon.com.br/dp/EXEMPLO0001", False, "7700000000000101", 312),
        ],
        "post_com_link": "Meu kit de elásticos está no link da bio 👉 https://shopee.com.br/exemplo-kit-elasticos-i.000.111",
        "legendas": [
            "Treino de 15 minutos sem equipamento 🔥",
            "3 erros que travam o seu agachamento",
            "Rotina de alongamento para quem trabalha sentado",
            "O que eu como em um dia de treino",
            "Desafio de 7 dias: abdômen em casa",
            "Mobilidade de quadril em 5 movimentos",
        ],
    },
    {
        "nome": "Casa Achadinhos",
        "cor": "#14B8A6",
        "descricao": "Achadinhos de casa e cozinha, foco em Shopee e TikTok Shop",
        "perfis": [
            ("tiktok", "casa.achadinhos", 1260000, "connected"),
            ("instagram", "casaachadinhos", 23400, "error"),
        ],
        "saude": {"dias": 12, "conta": "checkpoint", "proxy": "instavel", "ms": 2140},
        "links": [
            ("Mop giratório", "https://shopee.com.br/exemplo-mop-giratorio-i.000.222", True, "7700000000000202", 3420),
            ("Potes herméticos (kit 10)", "https://www.mercadolivre.com.br/exemplo-potes-hermeticos", False, "", 640),
        ],
        "troca": ("Mop giratório", "https://shopee.com.br/exemplo-mop-antigo-i.000.200"),
        "post_com_link": "Achei o mop mais barato aqui: shope.ee/exemplo123 corre que acaba!",
        "legendas": [
            "Achadinho de cozinha que custa menos de R$ 30",
            "5 organizadores que mudaram a minha geladeira",
            "Testei o mop giratório viral: vale a pena?",
            "Kit de potes herméticos da Shopee",
            "Luminária sem fio para o armário",
            "Escorredor dobrável: antes e depois",
        ],
    },
    {
        "nome": "Tech do Leo",
        "cor": "#6366F1",
        "descricao": "Reviews curtos de gadgets baratos, linguagem simples",
        "perfis": [
            ("youtube", "TechDoLeo", 58300, "connected"),
            ("tiktok", "techdoleo", 87600, "connected"),
        ],
        "saude": {"dias": 3, "conta": "ativa", "proxy": "sem_conexao", "ms": None},
        "links": [
            ("Fone bluetooth custo-benefício", "https://www.amazon.com.br/dp/EXEMPLO0002", True, "", 45),
        ],
        "post_com_link": "Review completo + link do fone: https://www.amazon.com.br/dp/EXEMPLO0002",
        "legendas": [
            "Fone bluetooth de R$ 89 vs AirPods",
            "Carregador portátil que eu uso todo dia",
            "Smartwatch barato: 30 dias de uso",
            "Teclado mecânico custo-benefício",
            "Webcam 1080p para home office",
            "Mouse sem fio silencioso",
        ],
    },
]

# Alcance/views diários por seguidor, por rede (só para os números ficarem plausíveis)
ESCALA = {"instagram": 0.35, "tiktok": 0.9, "youtube": 1.6}


def apagar_exemplos():
    ids = list(Workspace.objects.filter(name__endswith=SUFIXO).values_list("id", flat=True))
    PlatformPost.objects.filter(post__workspace_id__in=ids).delete()
    Post.objects.filter(workspace_id__in=ids).delete()
    return Workspace.objects.filter(id__in=ids).delete()[0]


def _serie_seguidores(final, dias, rnd):
    """Curva de seguidores crescendo até o valor atual."""
    inicio = int(final * rnd.uniform(0.78, 0.9))
    valores = []
    for i in range(dias):
        frac = i / (dias - 1)
        base = inicio + (final - inicio) * (frac**1.3)
        valores.append(int(base * rnd.uniform(0.997, 1.003)))
    valores[-1] = final
    return valores


class Command(BaseCommand):
    help = "Cria (ou apaga, com --apagar) avatares de exemplo com métricas fictícias."

    def add_arguments(self, parser):
        parser.add_argument("--apagar", action="store_true", help="Só apaga os exemplos.")

    @transaction.atomic
    def handle(self, *args, **opts):
        n = apagar_exemplos()
        if opts["apagar"]:
            self.stdout.write(f"Exemplos apagados ({n} registros).")
            return

        dono = (
            OrgMembership.objects.filter(org_role=OrgMembership.OrgRole.OWNER)
            .select_related("user", "organization")
            .first()
        )
        if not dono:
            self.stderr.write("Nenhum dono de organização encontrado.")
            return
        user, org = dono.user, dono.organization
        rnd = random.Random(42)
        agora = timezone.now()

        for spec in AVATARES:
            ws = Workspace.objects.create(
                organization=org,
                name=spec["nome"] + SUFIXO,
                primary_color=spec["cor"],
                description=spec["descricao"],
            )
            WorkspaceMembership.objects.create(
                user=user, workspace=ws, workspace_role=WorkspaceMembership.WorkspaceRole.OWNER
            )
            for plat, handle, seguidores, status in spec["perfis"]:
                conta = SocialAccount.objects.create(
                    workspace=ws,
                    platform=plat,
                    account_platform_id=f"demo-{plat}-{handle}",
                    account_name=spec["nome"],
                    account_handle=handle,
                    follower_count=seguidores,
                    connection_status=status,
                )
                self._metricas_conta(conta, seguidores, agora.date(), rnd)
                self._posts(ws, user, conta, seguidores, spec["legendas"], agora, rnd)
            self._saude_e_links(ws, user, spec, agora, rnd)

        self.stdout.write(self.style.SUCCESS(f"{len(AVATARES)} avatares de exemplo criados."))

    def _saude_e_links(self, ws, user, spec, agora, rnd):
        sd = spec["saude"]
        SaudeAvatar.objects.create(
            workspace=ws,
            inicio_aquecimento=timezone.localdate() - timedelta(days=sd["dias"]),
            saude_conta=sd["conta"],
            proxy_status=sd["proxy"],
            proxy_latencia_ms=sd["ms"],
            proxy_verificado_em=agora - timedelta(minutes=rnd.randint(5, 50)),
            observacoes="Dados de exemplo.",
        )
        criados = {}
        for titulo, destino, bio, catalogo, cliques in spec["links"]:
            criados[titulo] = LinkRoteado.objects.create(
                workspace=ws,
                titulo=titulo,
                destino=destino,
                na_bio=bio,
                produto_catalogo_id=catalogo,
                cliques=cliques,
                ultimo_clique_em=agora - timedelta(minutes=rnd.randint(3, 600)),
            )
        if spec.get("troca"):
            titulo, antigo = spec["troca"]
            lk = criados[titulo]
            TrocaDestino.objects.create(link=lk, destino_antigo=antigo, destino_novo=lk.destino, trocado_por=user)
        # Um post agendado com link (mostra a trava funcionando nos avatares em aquecimento)
        conta = ws.social_accounts.order_by("platform").first()
        if conta and spec.get("post_com_link"):
            quando = (agora + timedelta(days=3)).replace(hour=19, minute=0, second=0, microsecond=0)
            post = Post.objects.create(workspace=ws, author=user, caption=spec["post_com_link"], scheduled_at=quando)
            PlatformPost.objects.create(
                post=post, social_account=conta, status=PlatformPost.Status.SCHEDULED, scheduled_at=quando
            )

    def _metricas_conta(self, conta, seguidores, hoje, rnd):
        plat = conta.platform
        serie = _serie_seguidores(seguidores, DIAS_HISTORICO, rnd)
        linhas = []
        for i in range(DIAS_HISTORICO):
            dia = hoje - timedelta(days=DIAS_HISTORICO - 1 - i)
            fds = 1.25 if dia.weekday() >= 5 else 1.0
            base = serie[i] * ESCALA[plat] * fds * rnd.uniform(0.6, 1.5)
            ganho = max(serie[i] - serie[i - 1], 0) if i else 0
            if plat == "instagram":
                m = {"reach": base, "followers": serie[i], "follows": ganho}
            elif plat == "tiktok":
                m = {
                    "followers": serie[i],
                    "views": base,
                    "likes": base * 0.08,
                    "comments": base * 0.004,
                    "shares": base * 0.006,
                }
            else:  # youtube
                m = {
                    "views": base,
                    "watch_time": base * 0.6,
                    "avg_view_pct": rnd.uniform(38, 62),
                    "subscribers": ganho,
                    "likes": base * 0.04,
                    "comments": base * 0.003,
                    "shares": base * 0.002,
                }
            linhas += [
                AccountInsightsSnapshot(social_account=conta, metric_key=k, date=dia, value=round(float(v), 2))
                for k, v in m.items()
            ]
        AccountInsightsSnapshot.objects.bulk_create(linhas)

    def _posts(self, ws, user, conta, seguidores, legendas, agora, rnd):
        plat = conta.platform
        st = PlatformPost.Status

        def novo(legenda, status, quando, publicado=None, erro=""):
            post = Post.objects.create(
                workspace=ws, author=user, caption=legenda, scheduled_at=quando, published_at=publicado
            )
            return PlatformPost.objects.create(
                post=post,
                social_account=conta,
                status=status,
                scheduled_at=quando,
                published_at=publicado,
                platform_post_id=f"demo-{rnd.randrange(10**9)}" if publicado else "",
                publish_error=erro,
            )

        # Publicados nos últimos 45 dias, com métricas acumuladas (fotos em d+1, 3, 7, 14 e hoje)
        snaps = []
        for _ in range(12):
            quando = agora - timedelta(days=rnd.randint(1, 45), hours=rnd.randint(0, 12))
            pp = novo(rnd.choice(legendas), st.PUBLISHED, quando, publicado=quando)
            final = seguidores * ESCALA[plat] * rnd.uniform(0.5, 3.5)
            idade = (agora.date() - quando.date()).days
            for d in sorted({1, 3, 7, 14, idade}):
                if d > idade or d < 1:
                    continue
                v = final * (1 - 0.55 ** (d + 1))
                if plat == "instagram":
                    m = {
                        "reach": v,
                        "views": v * 1.3,
                        "likes": v * 0.06,
                        "comments": v * 0.004,
                        "saves": v * 0.01,
                        "shares": v * 0.008,
                    }
                    m["engagement"] = (m["likes"] + m["comments"] + m["saves"] + m["shares"]) / v * 100
                elif plat == "tiktok":
                    m = {"views": v, "likes": v * 0.09, "comments": v * 0.005, "shares": v * 0.012}
                    m["engagement"] = (m["likes"] + m["comments"] + m["shares"]) / v * 100
                else:
                    m = {
                        "views": v,
                        "watch_time": v * 0.7,
                        "avg_view_pct": rnd.uniform(35, 65),
                        "likes": v * 0.045,
                        "comments": v * 0.004,
                        "shares": v * 0.003,
                        "subscribers": v * 0.002,
                    }
                dia = quando.date() + timedelta(days=d)
                snaps += [
                    PostInsightsSnapshot(platform_post=pp, metric_key=k, date=dia, value=round(float(val), 2))
                    for k, val in m.items()
                ]
        PostInsightsSnapshot.objects.bulk_create(snaps, ignore_conflicts=True)

        # Agendados nos próximos 10 dias, entre 8h e 20h
        for _ in range(rnd.randint(2, 4)):
            dia = agora + timedelta(days=rnd.randint(1, 10))
            novo(rnd.choice(legendas), st.SCHEDULED, dia.replace(hour=rnd.randint(11, 23), minute=0, second=0))
        # Aguardando aprovação (equipe e, às vezes, cliente)
        novo(rnd.choice(legendas), st.PENDING_REVIEW, agora + timedelta(days=rnd.randint(2, 6)))
        if rnd.random() < 0.6:
            novo(rnd.choice(legendas), st.PENDING_CLIENT, agora + timedelta(days=rnd.randint(2, 6)))
        # Uma falha de publicação em alguns perfis
        if rnd.random() < 0.4:
            novo(rnd.choice(legendas), st.FAILED, agora - timedelta(days=1), erro="Exemplo: token expirado na rede.")
