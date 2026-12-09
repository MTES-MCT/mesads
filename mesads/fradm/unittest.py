from mesads.users.unittest import ClientTestCase as BaseClientTestCase

from .tests.factories import CommuneFactory, EPCIFactory, PrefectureFactory


class ClientTestCase(BaseClientTestCase):
    def setUp(self):
        """Create some prefectures, EPCI and communes useful for unittests."""
        super().setUp()
        self.commune = CommuneFactory(
            type_commune="COM",
            insee="01000",
            departement="01",
            libelle="Bourg-En-Bresse",
        )
        self.epci = EPCIFactory(
            siren="200029999",
            departement="01",
            name="CC Rives de l'Ain - Pays du Cerdon",
        )
        self.prefecture = PrefectureFactory(numero="01", libelle="Ain")
