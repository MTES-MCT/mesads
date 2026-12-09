from django.urls import reverse

from ..models import EPCI, Commune
from ..unittest import ClientTestCase
from .factories import CommuneFactory, EPCIFactory, PrefectureFactory


class TestCommuneAutocompleteView(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.COMMUNES = [
            self.commune,
            CommuneFactory(type_commune="COM"),
            CommuneFactory(type_commune="COM"),
            CommuneFactory(type_commune="COM"),
        ]
        self.base_url = reverse("fradm.autocomplete.commune")

    def test_get_queryset_anonymous(self):
        resp = self.anonymous_client.get(self.base_url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), len(self.COMMUNES))

    def test_get_queryset_logged(self):
        resp = self.auth_client.get(f"{self.base_url}?q=sdoifnadisofanio")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), 0)

        resp = self.auth_client.get(f"{self.base_url}?q={self.commune.libelle.lower()}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            len(resp.json()["results"]),
            1,
        )

    def test_queryset_with_departement_logged(self):
        url = reverse(
            "fradm.autocomplete.commune", kwargs={"departement": self.prefecture.numero}
        )

        resp = self.auth_client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            len(resp.json()["results"]),
            Commune.objects.filter(departement=self.prefecture.numero).count(),
        )

        resp = self.auth_client.get(f"{url}?q={self.commune.libelle.lower()}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), 1)


class TestEPCIAutocompleteView(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.EPCI = [self.epci, EPCIFactory(), EPCIFactory(), EPCIFactory()]
        self.base_url = reverse("fradm.autocomplete.epci")

    def test_get_queryset_anonymous(self):
        resp = self.anonymous_client.get(self.base_url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), len(self.EPCI))

    def test_get_queryset_logged(self):
        resp = self.auth_client.get(self.base_url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), len(self.EPCI))

        resp = self.auth_client.get(f"{self.base_url}?q=pa23noianr")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), 0)

        resp = self.auth_client.get(f"{self.base_url}?q={self.epci.name.lower()}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            len(resp.json()["results"]),
            1,
        )
        url = reverse(
            "fradm.autocomplete.epci", kwargs={"departement": self.prefecture.numero}
        )

        # Filter by departement
        resp = self.auth_client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            len(resp.json()["results"]),
            EPCI.objects.filter(departement=self.prefecture.numero).count(),
        )


class TestPrefectureAutocompleteView(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.PREFECTURES = [
            self.prefecture,
            PrefectureFactory(),
            PrefectureFactory(),
            PrefectureFactory(),
        ]
        self.base_url = reverse("fradm.autocomplete.prefecture")

    def test_get_queryset_anonymous(self):
        resp = self.anonymous_client.get(self.base_url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), len(self.PREFECTURES))

    def test_get_queryset_logged(self):
        resp = self.auth_client.get(f"{self.base_url}?q=xxx")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), 0)

        resp = self.auth_client.get(
            f"{self.base_url}?q={self.prefecture.libelle.lower()}"
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            len(resp.json()["results"]),
            1,
        )
