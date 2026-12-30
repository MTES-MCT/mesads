from django.urls import reverse

from mesads.app.models import (
    ADS,
    DemandeAccesLectureSeule,
)
from mesads.unittest import ClientTestCase
from mesads.users.models import ReadOnlyAccessAuditEntry


class TestConsultationADSSearchView(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.inspecteur_client, self.inspecteur_user = self.create_client()
        DemandeAccesLectureSeule.objects.create(
            user=self.inspecteur_user,
            administrator=self.ads_manager_administrator,
            statut=DemandeAccesLectureSeule.ACCEPTE,
        )
        self.ads = ADS.objects.create(
            id="12346",
            ads_manager=self.ads_manager_commune,
            ads_in_use=True,
            immatriculation_plate="FDJR-0D-01",
            owner_name="Chonchon Lantoine",
            owner_siret="123456781012",
            number="456",
        )

    def test_permissions(self):
        for client_name, client, expected_status in (
            ("anonymous", self.anonymous_client, 404),
            ("auth", self.auth_client, 404),
            ("ads_manager 35", self.client_gestionnaire, 404),
            ("inspecteur 35", self.inspecteur_client, 200),
        ):
            with self.subTest(client_name=client_name, expected_status=expected_status):
                resp = client.get(reverse("app.consultation_search"))
                self.assertEqual(resp.status_code, expected_status)

    def test_filter_on_administrator(self):
        response = self.inspecteur_client.get(
            reverse(
                "app.consultation_search",
                query={
                    "departement": self.ads_manager_administrator.prefecture.id,
                    "numero": self.ads.number,
                },
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([self.ads], list(response.context["results"]))

    def test_journal_recherche(self):
        self.inspecteur_client.get(
            reverse(
                "app.consultation_search",
                query={
                    "departement": self.ads_manager_administrator.prefecture.id,
                    "numero": self.ads.number,
                },
            )
        )
        entree = ReadOnlyAccessAuditEntry.objects.get()
        self.assertEqual(entree.user, self.inspecteur_user)
        self.assertEqual(entree.action, ReadOnlyAccessAuditEntry.Action.SEARCH)
        self.assertEqual(
            entree.criteres,
            {
                "departement": str(self.ads_manager_administrator.prefecture.id),
                "numero": self.ads.number,
            },
        )
        self.assertIsNone(entree.ads)

    def test_pas_de_journal_sans_recherche(self):
        self.inspecteur_client.get(reverse("app.consultation_search"))
        self.assertFalse(ReadOnlyAccessAuditEntry.objects.exists())

    def test_filter_on_commune(self):
        response = self.inspecteur_client.get(
            reverse(
                "app.consultation_search",
                query={
                    "departement": self.ads_manager_administrator.prefecture.id,
                    "commune": "bourg",
                },
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([self.ads], list(response.context["results"]))

    def test_filter_on_immatriculation(self):
        response = self.inspecteur_client.get(
            reverse(
                "app.consultation_search",
                query={
                    "departement": self.ads_manager_administrator.prefecture.id,
                    "immatriculation": "FDJR-0D-01",
                },
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([self.ads], list(response.context["results"]))

    def test_filter_on_owner_or_conducteur(self):
        response = self.inspecteur_client.get(
            reverse(
                "app.consultation_search",
                query={
                    "departement": self.ads_manager_administrator.prefecture.id,
                    "conducteur": "antoine chonchon",
                },
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([self.ads], list(response.context["results"]))

    def test_filter_on_siret(self):
        response = self.inspecteur_client.get(
            reverse(
                "app.consultation_search",
                query={
                    "departement": self.ads_manager_administrator.prefecture.id,
                    "siret": "123456781012",
                },
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([self.ads], list(response.context["results"]))

    def test_filter_on_numero(self):
        response = self.inspecteur_client.get(
            reverse(
                "app.consultation_search",
                query={
                    "departement": self.ads_manager_administrator.prefecture.id,
                    "numero": "456",
                },
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([self.ads], list(response.context["results"]))


class TestConsultationADSExportPDFView(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.inspecteur_client, self.inspecteur_user = self.create_client()
        DemandeAccesLectureSeule.objects.create(
            user=self.inspecteur_user,
            administrator=self.ads_manager_administrator,
            statut=DemandeAccesLectureSeule.ACCEPTE,
        )
        self.ads = ADS.objects.create(
            id="12346",
            ads_manager=self.ads_manager_commune,
            ads_in_use=True,
            immatriculation_plate="FDJR-0D-01",
            owner_name="Chonchon Lantoine",
            owner_siret="123456781012",
            number="456",
        )

    def test_get_pdf(self):
        response = self.inspecteur_client.get(
            reverse(
                "app.consultation_ads_export",
                kwargs={"ads_id": self.ads.id},
            )
        )
        self.assertEqual(response.status_code, 200)

        entree = ReadOnlyAccessAuditEntry.objects.get()
        self.assertEqual(entree.user, self.inspecteur_user)
        self.assertEqual(entree.action, ReadOnlyAccessAuditEntry.Action.EXPORT)
        self.assertEqual(entree.ads, self.ads)

    def test_consultation_ads(self):
        response = self.inspecteur_client.get(
            reverse("app.consultation_ads", kwargs={"ads_id": self.ads.id})
        )
        self.assertEqual(response.status_code, 200)

        entree = ReadOnlyAccessAuditEntry.objects.get()
        self.assertEqual(entree.user, self.inspecteur_user)
        self.assertEqual(entree.action, ReadOnlyAccessAuditEntry.Action.VIEW)
        self.assertEqual(entree.ads, self.ads)

    def test_get_pdf_404(self):
        response = self.inspecteur_client.get(
            reverse(
                "app.consultation_ads_export",
                kwargs={"ads_id": self.ads.id + 1},
            )
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(ReadOnlyAccessAuditEntry.objects.exists())
