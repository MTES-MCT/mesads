import random
from datetime import date

from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from faker import Faker

from mesads.app.models import ADS, ADSManager, ADSUser
from mesads.fradm.models import EPCI, Commune, Prefecture

# Date pivot entre les "anciennes" et les "nouvelles" ADS.
NEW_ADS_DATE = date(2014, 10, 1)


class Command(BaseCommand):
    help = (
        "Instancie des ADS (une ancienne et une nouvelle par paire) pour des "
        "ADSManager, à des fins de développement. Par défaut, pour les "
        "ADSManager de la préfecture 01."
    )

    def add_arguments(self, parser):
        target = parser.add_mutually_exclusive_group()
        target.add_argument(
            "-d",
            "--departement",
            type=str,
            default="01",
            help="Numéro de la préfecture dont on remplit les ADSManager (défaut: 01)",
        )
        target.add_argument(
            "-m",
            "--manager",
            type=int,
            help="Id de l'ADSManager à alimenter",
        )
        target.add_argument(
            "-a",
            "--all",
            action="store_true",
            help="Remplit tous les ADSManager",
        )
        parser.add_argument(
            "-n",
            "--count",
            type=int,
            default=1,
            help=(
                "Nombre de paires (ancienne + nouvelle) d'ADS "
                "par ADSManager (défaut: 1)"
            ),
        )

    def get_ads_managers(self, options):
        if options["all"]:
            return ADSManager.objects.all()

        if options["manager"] is not None:
            managers = ADSManager.objects.filter(id=options["manager"])
            if not managers.exists():
                raise CommandError(f"L'ADSManager {options['manager']} n'existe pas.")
            return managers

        departement = options["departement"]
        if not Prefecture.objects.filter(numero=departement).exists():
            raise CommandError(f"La préfecture {departement} n'existe pas.")
        return ADSManager.objects.filter(administrator__prefecture__numero=departement)

    def get_epci_commune(self, ads_manager):
        """Pour un ADSManager d'EPCI, renvoie une commune au hasard du
        département de l'EPCI."""
        if ads_manager.content_type_id != self.epci_content_type.id:
            return None
        departement = ads_manager.content_object.departement
        if departement not in self.communes_cache:
            self.communes_cache[departement] = list(
                Commune.objects.filter(departement=departement)
            )
        communes = self.communes_cache[departement]
        return random.choice(communes) if communes else None

    def build_ads(self, ads_manager, is_new):
        faker = self.faker
        if is_new:
            creation_date = faker.date_between(
                start_date=NEW_ADS_DATE, end_date="today"
            )
            attribution_date = None
            # Une nouvelle ADS est valable 5 ans : renouvellement éventuel.
            renew_date = random.choice(
                [None, faker.date_between(start_date=creation_date, end_date="today")]
            )
        else:
            creation_date = faker.date_between(
                start_date=date(1970, 1, 1), end_date=date(2014, 9, 30)
            )
            attribution_date = random.choice(
                [None, faker.date_between(start_date=creation_date, end_date="today")]
            )
            renew_date = None

        return ADS.objects.create(
            number=f"{ads_manager.id}-{faker.unique.bothify('#####')}",
            ads_manager=ads_manager,
            epci_commune=self.get_epci_commune(ads_manager),
            ads_creation_date=creation_date,
            attribution_date=attribution_date,
            ads_renew_date=renew_date,
            ads_in_use=True,
            accepted_cpam=random.choice([True, False, None]),
            vehicle_compatible_pmr=random.choice([True, False, None]),
            eco_vehicle=random.choice([True, False, None]),
            immatriculation_plate=faker.license_plate(),
            owner_name=faker.name(),
            owner_siret="",
            owner_phone=faker.phone_number(),
            owner_mobile=faker.phone_number(),
            owner_email=faker.safe_email(),
            notes=faker.sentence(nb_words=12),
        )

    def build_ads_user(self, ads, is_new):
        # Pour une nouvelle ADS, l'exploitant est forcément le titulaire.
        if is_new:
            status = ADSUser.TITULAIRE_EXPLOITANT
        else:
            status = random.choice([value for value, _ in ADSUser.ADS_USER_STATUS])

        is_titulaire = status == ADSUser.TITULAIRE_EXPLOITANT
        ADSUser.objects.create(
            ads=ads,
            status=status,
            # Le nom du titulaire est porté par ADS.owner_name.
            name="" if is_titulaire else self.faker.name(),
            siret="",
            license_number=self.faker.bothify("LIC-########"),
            date_location_gerance=(
                self.faker.date_between(
                    start_date=ads.ads_creation_date, end_date="today"
                )
                if status == ADSUser.LOCATAIRE_GERANT
                else None
            ),
        )

    def handle(self, *args, **options):
        count = options["count"]
        if count <= 0:
            raise CommandError("Le nombre de paires d'ADS doit être supérieur à zéro.")

        managers = self.get_ads_managers(options)
        managers = managers.filter(is_locked=False)

        self.faker = Faker("fr_FR")
        self.epci_content_type = ContentType.objects.get_for_model(EPCI)
        self.communes_cache = {}

        managers_count = 0
        with transaction.atomic():
            for ads_manager in managers.iterator():
                for _ in range(count):
                    ads = self.build_ads(ads_manager, is_new=True)
                    self.build_ads_user(ads, is_new=True)
                    ads = self.build_ads(ads_manager, is_new=False)
                    self.build_ads_user(ads, is_new=False)
                managers_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"{managers_count * count * 2} ADS créées pour "
                f"{managers_count} ADSManager."
            )
        )
