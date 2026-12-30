import random
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from faker import Faker

from mesads.app.models import ADS, ADSManager, EntreeRegistreTransaction

NB_ENTREES = 10


class Command(BaseCommand):
    help = (
        "Instancie des entrées au registre des transactions pour un ADSManager, "
        "à des fins de développement. Les entrées portent sur une ancienne ADS "
        "existante du gestionnaire, ou sur une ADS créée pour l'occasion."
    )

    def add_arguments(self, parser):
        parser.add_argument("manager_id", type=int, help="Id de l'ADSManager")

    def get_or_create_ancienne_ads(self, ads_manager):
        ads = (
            ADS.objects.filter(
                ads_manager=ads_manager,
                ads_creation_date__lt=settings.OLD_ADS_DATE,
            )
            .order_by("id")
            .first()
        )
        if ads is not None:
            return ads, False

        faker = self.faker
        creation_date = faker.date_between(
            start_date=date(1970, 1, 1), end_date=settings.OLD_ADS_DATE
        )
        ads = ADS.objects.create(
            number=f"{ads_manager.id}-{faker.bothify('#####')}",
            ads_manager=ads_manager,
            ads_creation_date=creation_date,
            ads_in_use=True,
            immatriculation_plate=faker.license_plate(),
            owner_name=faker.name(),
            owner_phone=faker.phone_number(),
            owner_email=faker.safe_email(),
        )
        return ads, True

    def build_entree(self, ads):
        faker = self.faker
        statut = random.choice(
            [value for value, _ in EntreeRegistreTransaction.STATUTS]
        )
        is_enregistree = statut == EntreeRegistreTransaction.ENREGISTREE
        autres_documents = random.choice([True, False])

        return EntreeRegistreTransaction.objects.create(
            ads=ads,
            statut=statut,
            date_transaction=faker.date_between(start_date="-5y", end_date="today"),
            montant_transaction=Decimal(random.randint(20_000, 250_000)),
            ancien_exploitant=faker.name(),
            nouvel_exploitant=random.choice([faker.name(), faker.company()]),
            siren_nouvel_exploitant=faker.siren().replace(" ", ""),
            demande_cession=is_enregistree or random.choice([True, False]),
            justificatif_exploitation=is_enregistree or random.choice([True, False]),
            justificatif_montant=is_enregistree or random.choice([True, False]),
            kbis_ou_siren=is_enregistree or random.choice([True, False]),
            autres_documents=autres_documents,
            autres_documents_description=(
                faker.sentence(nb_words=4) if autres_documents else ""
            ),
            documents_complet=is_enregistree,
        )

    def handle(self, *args, **options):
        try:
            ads_manager = ADSManager.objects.get(id=options["manager_id"])
        except ADSManager.DoesNotExist:
            raise CommandError(f"L'ADSManager {options['manager_id']} n'existe pas.")

        self.faker = Faker("fr_FR")

        with transaction.atomic():
            ads, created = self.get_or_create_ancienne_ads(ads_manager)
            for _ in range(NB_ENTREES):
                self.build_entree(ads)

        origine = "créée" if created else "existante"
        self.stdout.write(
            self.style.SUCCESS(
                f"{NB_ENTREES} entrées au registre des transactions créées pour "
                f"l'ADSManager {ads_manager.id}, sur l'ADS {origine} {ads.number}."
            )
        )
