"""
Règle d'accès : seul un gestionnaire (ADSManagerRequest acceptée) peut écrire.
Les autres profils autorisés (préfecture, staff) sont en lecture seule.
"""

from http import HTTPStatus

from django.urls import reverse

from mesads.app.models import (
    ADSManager,
    ADSManagerRequest,
    EntreeRegistreTransaction,
)
from mesads.app.tests.factories import (
    ADSFactory,
    ADSManagerFactory,
    EntreeRegistreTransactionFactory,
    InscriptionListeAttenteFactory,
)
from mesads.unittest import ClientTestCase


class TestLectureSeule(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.ads = ADSFactory(ads_manager=self.ads_manager_city35)
        self.entree = EntreeRegistreTransactionFactory(
            ads=self.ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )
        self.inscription = InscriptionListeAttenteFactory(
            ads_manager=self.ads_manager_city35
        )

        # Objets d'un gestionnaire rattaché à une autre préfecture.
        autre_manager = ADSManagerFactory()
        self.autre_ads = ADSFactory(ads_manager=autre_manager)
        self.autre_entree = EntreeRegistreTransactionFactory(ads=self.autre_ads)
        self.autre_inscription = InscriptionListeAttenteFactory(
            ads_manager=autre_manager
        )

    def manager_kwargs(self, **kwargs):
        return {"manager_id": self.ads_manager_city35.id, **kwargs}

    def urls_consultation(self):
        return {
            "ads": reverse(
                "app.ads-manager.consultation-ads",
                kwargs=self.manager_kwargs(ads_id=self.ads.id),
            ),
            "entree": reverse(
                "app.transaction-consultation",
                kwargs=self.manager_kwargs(entree_id=self.entree.id),
            ),
            "inscription": reverse(
                "app.liste_attente_inscription_consultation",
                kwargs=self.manager_kwargs(inscription_id=self.inscription.id),
            ),
        }

    def urls_ecriture(self):
        return {
            "ads": reverse(
                "app.ads.detail", kwargs=self.manager_kwargs(ads_id=self.ads.id)
            ),
            "entree": reverse(
                "app.transaction-edition",
                kwargs=self.manager_kwargs(entree_id=self.entree.id),
            ),
            "inscription": reverse(
                "app.liste_attente_inscription_update",
                kwargs=self.manager_kwargs(inscription_id=self.inscription.id),
            ),
        }

    def test_consultation_accessible_en_lecture(self):
        for client_name, client in (
            ("prefecture", self.ads_manager_administrator_35_client),
            ("staff", self.admin_client),
            ("gestionnaire", self.ads_manager_city35_client),
        ):
            for name, url in self.urls_consultation().items():
                with self.subTest(client=client_name, url=name):
                    self.assertEqual(client.get(url).status_code, HTTPStatus.OK)

    def test_consultation_refusee_aux_autres(self):
        for name, url in self.urls_consultation().items():
            with self.subTest(url=name):
                self.assertEqual(
                    self.auth_client.get(url).status_code, HTTPStatus.NOT_FOUND
                )

    def test_ecriture_refusee_hors_gestionnaire(self):
        for client_name, client in (
            ("prefecture", self.ads_manager_administrator_35_client),
            ("staff", self.admin_client),
        ):
            for name, url in self.urls_ecriture().items():
                with self.subTest(client=client_name, url=name):
                    self.assertEqual(client.get(url).status_code, HTTPStatus.NOT_FOUND)

    def test_prefecture_idor_objet_d_un_autre_gestionnaire(self):
        client = self.ads_manager_administrator_35_client
        for name, url in (
            (
                "consultation-ads",
                reverse(
                    "app.ads-manager.consultation-ads",
                    kwargs=self.manager_kwargs(ads_id=self.autre_ads.id),
                ),
            ),
            (
                "transaction-consultation",
                reverse(
                    "app.transaction-consultation",
                    kwargs=self.manager_kwargs(entree_id=self.autre_entree.id),
                ),
            ),
            (
                "transaction-historique",
                reverse(
                    "app.transaction-historique",
                    kwargs=self.manager_kwargs(entree_id=self.autre_entree.id),
                ),
            ),
            (
                "inscription-consultation",
                reverse(
                    "app.liste_attente_inscription_consultation",
                    kwargs=self.manager_kwargs(
                        inscription_id=self.autre_inscription.id
                    ),
                ),
            ),
        ):
            with self.subTest(url=name):
                self.assertEqual(client.get(url).status_code, HTTPStatus.NOT_FOUND)

    def test_modification_ads_manager_reservee_au_gestionnaire(self):
        url = reverse("app.ads-manager.detail", kwargs=self.manager_kwargs())

        for client_name, client in (
            ("prefecture", self.ads_manager_administrator_35_client),
            ("staff", self.admin_client),
        ):
            with self.subTest(client=client_name):
                self.assertEqual(client.get(url).status_code, HTTPStatus.OK)
                resp = client.post(url, {"no_ads_declared": "on"})
                self.assertEqual(resp.status_code, HTTPStatus.NOT_FOUND)
                self.assertFalse(
                    ADSManager.objects.get(
                        id=self.ads_manager_city35.id
                    ).no_ads_declared
                )

        # Gestionnaire d'une administration sans ADS : l'écriture est acceptée.
        manager_sans_ads = ADSManagerFactory()
        ADSManagerRequest.objects.create(
            user=self.ads_manager_city35_user,
            ads_manager=manager_sans_ads,
            statut=ADSManagerRequest.ACCEPTE,
        )
        resp = self.ads_manager_city35_client.post(
            reverse(
                "app.ads-manager.detail", kwargs={"manager_id": manager_sans_ads.id}
            ),
            {"no_ads_declared": "on"},
        )
        self.assertEqual(resp.status_code, HTTPStatus.FOUND)
        manager_sans_ads.refresh_from_db()
        self.assertTrue(manager_sans_ads.no_ads_declared)

    def test_liste_transactions_liens_selon_profil(self):
        url = reverse("app.transaction-liste", kwargs=self.manager_kwargs())
        edition = f'href="{self.urls_ecriture()["entree"]}"'
        consultation = f'href="{self.urls_consultation()["entree"]}"'

        resp = self.ads_manager_administrator_35_client.get(url)
        self.assertFalse(resp.context["is_manager"])
        self.assertContains(resp, consultation)
        self.assertNotContains(resp, edition)

        resp = self.ads_manager_city35_client.get(url)
        self.assertTrue(resp.context["is_manager"])
        self.assertContains(resp, edition)
        self.assertNotContains(resp, consultation)

    def test_historique_transaction_lien_selon_profil(self):
        url = reverse(
            "app.transaction-historique",
            kwargs=self.manager_kwargs(entree_id=self.entree.id),
        )
        edition = f'href="{self.urls_ecriture()["entree"]}"'
        consultation = f'href="{self.urls_consultation()["entree"]}"'

        resp = self.ads_manager_city35_client.get(url)
        self.assertContains(resp, edition)
        self.assertNotContains(resp, consultation)

        resp = self.ads_manager_administrator_35_client.get(url)
        self.assertContains(resp, consultation)
        self.assertNotContains(resp, edition)
