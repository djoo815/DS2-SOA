from django.apps import AppConfig


class TunisovereignCoreConfig(AppConfig):
    name = "backend.tunisovereign_core"
    label = "tunisovereign_core"
    verbose_name = "TuniSkill-DID Core"

    def ready(self):
        from . import signals  # noqa: F401  (registers the ML snapshot receiver)
