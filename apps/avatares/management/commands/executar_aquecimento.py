"""Executa as sessões previstas em um JSON da Gestão de Aquecimento.

Configure o Agendador de Tarefas/cron para chamar este comando a cada minuto.
Use --agora para ignorar a agenda em uma execução manual.
"""

import os

from django.core.management.base import BaseCommand, CommandError

from ...aquecimento import carregar_configuracao
from ...automation import executar_rotina, rotinas_devidas


class Command(BaseCommand):
    help = "Executa no AdsPower/Playwright as rotinas de aquecimento previstas no minuto atual."

    def add_arguments(self, parser):
        parser.add_argument("config", help="Caminho do JSON exportado pela Gestão de Aquecimento.")
        parser.add_argument("--perfil", help="Filtra pelo ID interno ou pelo user_id do AdsPower.")
        parser.add_argument("--agora", action="store_true", help="Ignora dias e horários e executa agora.")
        parser.add_argument(
            "--adspower-url",
            default=os.environ.get("ADSPOWER_API_URL", "http://local.adspower.net:50325"),
            help="URL da API local do AdsPower.",
        )

    def handle(self, *args, **options):
        try:
            config = carregar_configuracao(options["config"])
            rotinas = rotinas_devidas(config, forcar=options["agora"], perfil=options["perfil"])
        except (TypeError, ValueError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        if not rotinas:
            self.stdout.write("Nenhuma rotina ativa prevista neste minuto.")
            return

        falhas = []
        for rotina in rotinas:
            try:
                resultado = executar_rotina(rotina, options["adspower_url"])
            except Exception as exc:  # continua nos demais perfis e devolve erro no fim
                falhas.append(f"{rotina['nome']}: {exc}")
                self.stderr.write(self.style.ERROR(f"Falha em {rotina['nome']}: {exc}"))
                continue
            self.stdout.write(
                self.style.SUCCESS(
                    f"{rotina['nome']}: {resultado['curtidas']}/{resultado['curtidas_alvo']} curtidas, "
                    f"{resultado['duracao_segundos']} s."
                )
            )
        if falhas:
            raise CommandError("Algumas rotinas falharam: " + " | ".join(falhas))
