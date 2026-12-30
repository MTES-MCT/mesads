import random

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from faker import Faker

from mesads.app.models import ADSManager, InscriptionListeAttente
from mesads.app.services.liste_attente import set_next_date_fin_validite

NB_INSCRIPTIONS = 10


class Command(BaseCommand):
    help = (
        "Instancie des inscriptions à la liste d'attente d'un ADSManager, "
        "à des fins de développement."
    )

    def add_arguments(self, parser):
        parser.add_argument("manager_id", type=int, help="Id de l'ADSManager")

    def get_base_numero(self, ads_manager):
        """Même préfixe que la génération automatique du formulaire
        (InscriptionListeAttenteForm.save)."""
        model = ads_manager.content_type.model
        content_object = ads_manager.content_object
        if model == "commune":
            return content_object.insee
        if model == "epci":
            return content_object.departement
        if model == "prefecture":
            return content_object.numero
        return ""

    def build_numero(self, ads_manager, date_depot):
        count = InscriptionListeAttente.objects.filter(
            date_depot_inscription=date_depot,
            ads_manager=ads_manager,
        ).count()
        return (
            f"{self.get_base_numero(ads_manager)}"
            f"{date_depot.strftime('%d%m%Y')}{count + 1:04d}"
        )

    def build_inscription(self, ads_manager):
        faker = self.faker
        date_depot = faker.date_between(start_date="-3y", end_date="today")
        date_renouvellement = random.choice(
            [None, faker.date_between(start_date=date_depot, end_date="today")]
        )
        status = random.choice([value for value, _ in InscriptionListeAttente.STATUTS])
        date_contact = None
        delai_reponse = None
        if status != InscriptionListeAttente.INSCRIT:
            date_contact = faker.date_between(start_date=date_depot, end_date="today")
            delai_reponse = random.choice([15, 30, 60])

        inscription = InscriptionListeAttente(
            ads_manager=ads_manager,
            numero=self.build_numero(ads_manager, date_depot),
            nom=faker.last_name(),
            prenom=faker.first_name(),
            numero_licence=faker.bothify("LIC-########"),
            numero_telephone=faker.phone_number(),
            email=faker.safe_email(),
            adresse=faker.address().replace("\n", " "),
            date_depot_inscription=date_depot,
            date_dernier_renouvellement=date_renouvellement,
            commentaire=random.choice(["", faker.sentence(nb_words=10)]),
            status=status,
            date_contact=date_contact,
            delai_reponse=delai_reponse,
        )
        set_next_date_fin_validite(inscription)
        inscription.save()
        return inscription

    def handle(self, *args, **options):
        try:
            ads_manager = ADSManager.objects.get(id=options["manager_id"])
        except ADSManager.DoesNotExist:
            raise CommandError(f"L'ADSManager {options['manager_id']} n'existe pas.")

        self.faker = Faker("fr_FR")

        with transaction.atomic():
            for _ in range(NB_INSCRIPTIONS):
                self.build_inscription(ads_manager)

        self.stdout.write(
            self.style.SUCCESS(
                f"{NB_INSCRIPTIONS} inscriptions à la liste d'attente créées pour "
                f"l'ADSManager {ads_manager.id}."
            )
        )
