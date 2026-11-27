from django.apps import AppConfig


class AvataresConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.avatares"
    verbose_name = "Avatares"

    def ready(self):
        from . import demo_guard, travas

        demo_guard.aplicar()
        travas.aplicar()
