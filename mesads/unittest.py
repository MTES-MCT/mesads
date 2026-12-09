import logging
from datetime import date

from mesads.app.tests.factories import (
    ADSManagerAdministratorFactory,
    ADSManagerFactory,
    ADSManagerRequestFactory,
    DemandeGestionPrefectureFactory,
)
from mesads.fradm.unittest import ClientTestCase as BaseClientTestCase

from .app.models import (
    DemandeGestionPrefecture,
)


class ClientTestCase(BaseClientTestCase):
    def setUp(self):
        """Create the following attributes:

        * client_gestionnaire: ADSManager of the city of Melesse
        (which belongs to the prefecture 35 - Ille-et-Vilaine)
        * client_prefecture =
        ADSManagerAdministrator of the Prefecture of 35 - Ille-et-Vilaine
        """
        super().setUp()

        self.ads_manager_administrator = ADSManagerAdministratorFactory(
            prefecture=self.prefecture
        )
        self.ads_manager_prefecture = ADSManagerFactory(
            for_object=self.prefecture, administrator=self.ads_manager_administrator
        )
        self.ads_manager_commune = ADSManagerFactory(
            content_object=self.commune, administrator=self.ads_manager_administrator
        )
        self.ads_manager_epci = ADSManagerFactory(
            content_object=self.epci, administrator=self.ads_manager_administrator
        )

        # Create User and authenticate
        self.client_gestionnaire, self.user_gestionnaire = self.create_client()

        # Give permissions to client by creating an entry in ADSManagerRequest
        self.ads_manager_request = ADSManagerRequestFactory(
            user=self.user_gestionnaire,
            ads_manager=self.ads_manager_commune,
            accepted_at=date.today(),
        )

        # Create User and authenticate
        (
            self.client_prefecture,
            self.user_prefecture,
        ) = self.create_client()

        self.demande_gestion_prefecture = DemandeGestionPrefectureFactory(
            user=self.user_prefecture,
            administrator=self.ads_manager_administrator,
            statut=DemandeGestionPrefecture.ACCEPTE,
            accepted_at=date.today(),
        )
        # Disable logging below critical to avoid useless messages during
        # unittests (requests error 404 for example).
        logging.disable(logging.CRITICAL)

    def tearDown(self):
        # Enable logging
        logging.disable(logging.NOTSET)
