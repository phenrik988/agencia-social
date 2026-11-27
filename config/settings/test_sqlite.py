"""Testes com SQLite, para rodar sem PostgreSQL instalado (fork).

Uso: pytest --ds=config.settings.test_sqlite apps/avatares
Alguns testes do projeto original dependem de recursos do PostgreSQL; para a
suíte completa, use o settings padrão (config.settings.test) com Postgres.
"""

from .test import *  # noqa: F401, F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    },
}
