import random

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from faker import Faker

from mesads.fradm.models import Commune, Prefecture
from mesads.vehicules_relais.models import Proprietaire, Vehicule

MODELES = ["Sixtroene", "Peujoe", "Reno", "Volsvagen", "Forde", "Dafia", "Opele", "Odi"]


class Command(BaseCommand):
    help = "Instanciate vehicule and proprietaire for dev purpose."

    def add_arguments(self, parser):
        parser.add_argument(
            "-n",
            "--vehicule-number",
            type=int,
            help="Nombre de véhicules à instancier",
            default="100",
        )
        parser.add_argument(
            "-d", "--departement", type=str, help="Numéro du département", default="01"
        )

    def create_proprietaire(self, faker):
        return Proprietaire.objects.create(
            nom=faker.name(), email=faker.safe_email(), telephone=faker.phone_number()
        )

    def handle(self, *args, **options):
        vehicule_number = options["vehicule_number"]
        departement = options["departement"]

        if vehicule_number <= 0:
            raise CommandError(
                "Le nombre de vehicule a instancier doit être supérieur à zéro."
            )

        try:
            prefecture = Prefecture.objects.get(numero=departement)
        except Prefecture.DoesNotExist:
            raise CommandError(f"Département {departement} does not exist.")
        communes = Commune.objects.filter(departement=departement)
        nb_communes = communes.count()

        faker = Faker("fr_FR")

        with transaction.atomic():
            proprietaire = self.create_proprietaire(faker)
            count = 0
            for i in range(0, vehicule_number):
                Vehicule.objects.create(
                    proprietaire=proprietaire,
                    departement=prefecture,
                    immatriculation=faker.license_plate(),
                    modele=random.choice(MODELES),
                    motorisation=random.choice(Vehicule.MOTORISATIONS),
                    date_mise_circulation=faker.date_between(
                        start_date="-10y", end_date="today"
                    ),
                    nombre_places=random.randint(2, 7),
                    pmr=random.choice([True, False, None]),
                    commune_localisation=communes[random.randint(0, nb_communes - 1)],
                )
                count += 1

                # On instancie max 10 vehicule par proprietaire,
                # alors a 10, on en créé un nouveau
                if count == 10:
                    count = 0
                    proprietaire = self.create_proprietaire(faker)

        self.stdout.write(
            self.style.SUCCESS(
                f"{vehicule_number} created on departement for {departement}."
            )
        )
