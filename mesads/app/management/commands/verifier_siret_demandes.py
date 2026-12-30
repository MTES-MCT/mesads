import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from mesads.app.models import ADSManagerRequest
from mesads.app.services.verification_siret import (
    demandes_a_verifier,
    is_valid_siret,
    verifier_siret_demande,
)

# L'API Sirene accepte 30 requêtes par minute : une pause de 2,1 s entre deux
# appels reste juste en dessous.
PAUSE = 2.1
ATTENTE_INDISPONIBILITE = 60
NB_ESSAIS = 5


class Command(BaseCommand):
    help = (
        "Vérifie auprès de l'INSEE le SIRET ProConnect de toutes les demandes "
        "de gestion ADS qui ne l'ont pas encore été, en respectant le quota de "
        "l'API Sirene"
    )

    def handle(self, *args, **options):
        if not settings.INSEE_TOKEN:
            raise CommandError("INSEE_TOKEN n'est pas configuré.")

        pause = PAUSE

        demandes = demandes_a_verifier().exclude(siret_proconnect="")

        self.stdout.write(
            f"{demandes.count()} demandes à vérifier "
            f"(durée estimée : {demandes.count() * PAUSE / 3600:.1f} h)."
        )

        count = 0
        for demande in demandes:
            self.verifier(demande)
            count += 1
            if is_valid_siret(demande.siret_proconnect):
                time.sleep(pause)

        self.stdout.write(self.style.SUCCESS(f"Terminé : {count} demandes vérifiées"))

    def verifier(self, demande):
        """Vérifie une demande, en réessayant tant que l'INSEE est
        indisponible."""
        for essai in range(1, NB_ESSAIS + 1):
            statut = verifier_siret_demande(demande)
            if statut != ADSManagerRequest.VERIFICATION_SIRET_EN_ATTENTE:
                return statut
            if essai < NB_ESSAIS:
                self.stderr.write(
                    f"INSEE indisponible (essai {essai}/{NB_ESSAIS}), "
                    f"nouvel essai dans {ATTENTE_INDISPONIBILITE:g} s."
                )
                time.sleep(ATTENTE_INDISPONIBILITE)

        raise CommandError(f"INSEE indisponible après {NB_ESSAIS} essais")
