import datetime

from mesads.fradm.tests.factories import PrefectureFactory
from mesads.fradm.unittest import ClientTestCase as BaseClientTestCase
from mesads.vehicules_relais.models import Proprietaire, Vehicule


class ClientTestCase(BaseClientTestCase):
    def setUp(self):
        """Create a proprietaire object, and register vehicules to it."""
        super().setUp()

        self.proprietaire_client, self.proprietaire_user = self.create_client()

        self.proprietaire = Proprietaire.objects.create(nom="Propriétaire")
        self.proprietaire.users.set([self.proprietaire_user])

        self.gironde = PrefectureFactory(numero="33")

        # Assign three vehicules to the proprietaire in Ain.
        self.vehicule_1 = Vehicule.objects.create(
            proprietaire=self.proprietaire,
            departement=self.prefecture,
            immatriculation="123-456-789",
            modele="Peugeot 308",
            motorisation="essence",
            date_mise_circulation=datetime.date(2019, 1, 1),
            nombre_places=4,
            pmr=False,
            commune_localisation=None,
        )
        Vehicule.objects.create(
            proprietaire=self.proprietaire,
            departement=self.prefecture,
            immatriculation="666-666-666",
            modele="Range rover",
            motorisation="essence",
            date_mise_circulation=datetime.date(2020, 5, 1),
            nombre_places=4,
            pmr=True,
            commune_localisation=None,
        )
        Vehicule.objects.create(
            proprietaire=self.proprietaire,
            departement=self.prefecture,
            immatriculation="AAAA-AAAA",
            modele="Tesla modele S",
            motorisation="electrique",
            date_mise_circulation=datetime.date(2023, 5, 1),
            nombre_places=4,
            pmr=False,
            commune_localisation=None,
        )
        # Assign one vehicule to the proprietaire in Gironde
        Vehicule.objects.create(
            proprietaire=self.proprietaire,
            departement=self.gironde,
            immatriculation="BBBB-BBBB",
            modele="Renault Clio",
            motorisation="hybride",
            date_mise_circulation=datetime.date(2023, 5, 1),
            nombre_places=4,
            pmr=False,
            commune_localisation=None,
        )

        # Assign one vehicule to another proprietaire in Ille-et-Vilaine
        other_proprietaire = Proprietaire.objects.create(nom="Un autre propriétaire")
        Vehicule.objects.create(
            proprietaire=other_proprietaire,
            departement=self.prefecture,
            immatriculation="CCC-CCC-CCC",
            modele="Tesla modele S",
            motorisation="electrique",
            date_mise_circulation=datetime.date(2025, 5, 1),
            nombre_places=4,
            pmr=False,
            commune_localisation=None,
        )
