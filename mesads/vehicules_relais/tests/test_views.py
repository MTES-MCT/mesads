import datetime
import io

from django.urls import reverse
from pypdf import PdfReader

from mesads.app.models import ADSManagerAdministrator, DemandeGestionPrefecture
from mesads.fradm.models import Commune, Prefecture
from mesads.fradm.tests.factories import PrefectureFactory
from mesads.vehicules_relais.models import Proprietaire, Vehicule

from .unittest import ClientTestCase


class TestIndexView(ClientTestCase):
    def test_200(self):
        resp = self.anonymous_client.get(reverse("vehicules-relais.index"))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.headers["Location"], reverse("vehicules-relais.search"))


class TestSearchView(ClientTestCase):
    def test_get(self):
        url = reverse("vehicules-relais.search")
        resp = self.anonymous_client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.context["is_proprietaire"])

        resp = self.proprietaire_client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["is_proprietaire"])

    def test_search(self):
        url = reverse("vehicules-relais.search")
        resp = self.admin_client.get(url, {"departement": self.prefecture.id})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 4)

        # 1 vehicules in Gironde
        resp = self.admin_client.get(url, {"departement": self.gironde.id})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 1)

        # 1 vehicule with this immatriculation
        resp = self.admin_client.get(
            url, {"immatriculation": self.vehicule_1.immatriculation}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 1)

        # Ensure dashes are ignored
        resp = self.admin_client.get(
            url,
            {"immatriculation": self.vehicule_1.immatriculation.replace("-", "")},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 1)

        # 1 vehicule with this immatriculation in Ain
        resp = self.admin_client.get(
            url,
            {
                "immatriculation": self.vehicule_1.immatriculation,
                "departement": self.prefecture.id,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 1)

    def test_ordering(self):
        """Ensure vehicules are ordered by numero"""
        paris = PrefectureFactory(numero="75")
        url = reverse("vehicules-relais.search")

        resp = self.admin_client.get(url, {"departement": paris.id})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 0)

        for numero in (
            "75-01",
            "75-02",
            "75-101",
            "75-12",
            "75-03",
        ):
            vehicule = Vehicule.objects.create(
                proprietaire=self.proprietaire,
                departement=paris,
                immatriculation="666-666-666",
                modele="Range rover",
                motorisation="essence",
                date_mise_circulation=datetime.date(2020, 5, 1),
                nombre_places=4,
                pmr=True,
                commune_localisation=None,
            )
            vehicule.numero = numero
            vehicule.save()

        resp = self.admin_client.get(url, {"departement": paris.id})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 5)
        self.assertEqual(resp.context["object_list"][0].numero, "75-01")
        self.assertEqual(resp.context["object_list"][1].numero, "75-02")
        self.assertEqual(resp.context["object_list"][2].numero, "75-03")
        self.assertEqual(resp.context["object_list"][3].numero, "75-12")
        self.assertEqual(resp.context["object_list"][4].numero, "75-101")


class TestVehiculeView(ClientTestCase):
    def test_get(self):
        vehicule = Vehicule.objects.first()
        for client in self.anonymous_client, self.proprietaire_client:
            resp = client.get(
                reverse("vehicules-relais.vehicule", kwargs={"numero": vehicule.numero})
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.context["vehicule"], vehicule)

            resp = client.get(
                reverse("vehicules-relais.vehicule", kwargs={"numero": "33-999"})
            )
            self.assertEqual(resp.status_code, 404)


class TestProprietaireListView(ClientTestCase):
    def test_get(self):
        url = reverse("vehicules-relais.proprietaire")
        resp = self.anonymous_client.get(url)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            resp.headers["Location"],
            f"{reverse('override.login')}?next={url}",
        )

        # Admin user is not propriétaire
        resp = self.admin_client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.context["is_proprietaire"])
        self.assertEqual(resp.context["proprietaire_list"].count(), 0)

        # Proprietaire user
        resp = self.proprietaire_client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["is_proprietaire"])
        self.assertEqual(resp.context["proprietaire_list"].count(), 1)

        # Append another proprietaire object to the user
        obj = Proprietaire.objects.create(nom="Another one")
        obj.save()
        obj.users.add(self.proprietaire_user)

        resp = self.proprietaire_client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["is_proprietaire"])
        self.assertEqual(resp.context["proprietaire_list"].count(), 2)


class TestProprietaireCreateView(ClientTestCase):
    def test_view(self):
        client, user = self.create_client()

        url = reverse("vehicules-relais.proprietaire.new")
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Proprietaire.objects.filter(users__in=[user]).count(), 0)

        resp = client.post(
            url,
            {
                "nom": "xxx",
                "siret": "11111222223333",
                "telephone": "0609020233",
                "email": "proprietaire@mesads.beta.gouv.fr",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Proprietaire.objects.filter(users__in=[user]).count(), 1)


class TestProprietaireDetailView(ClientTestCase):
    def test_view(self):
        # Proprietaire with vehicules.
        # Cannot be deleted because vehicules are attached to it.
        resp = self.proprietaire_client.get(
            reverse(
                "vehicules-relais.proprietaire.detail",
                kwargs={"proprietaire_id": self.proprietaire.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.proprietaire.id, resp.context["object"].id)

        # Proprietaire without vehicules
        client, user = self.create_client()
        proprietaire_without_vehicules = Proprietaire.objects.create(
            nom="Propriétaire sans véhicules"
        )
        proprietaire_without_vehicules.users.add(user)
        resp = client.get(
            reverse(
                "vehicules-relais.proprietaire.detail",
                kwargs={"proprietaire_id": proprietaire_without_vehicules.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(proprietaire_without_vehicules.id, resp.context["object"].id)

        # Admin user should be able to access any proprietaire object
        resp = self.admin_client.get(
            reverse(
                "vehicules-relais.proprietaire.detail",
                kwargs={"proprietaire_id": proprietaire_without_vehicules.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(proprietaire_without_vehicules.id, resp.context["object"].id)

    def test_ordering(self):
        """Ensure vehicules are ordered by numero"""
        proprietaire = Proprietaire.objects.create(nom="Propriétaire sans véhicules")
        resp = self.admin_client.get(
            reverse(
                "vehicules-relais.proprietaire.detail",
                kwargs={"proprietaire_id": proprietaire.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 0)

        paris = PrefectureFactory(numero="75")
        for numero in (
            "75-01",
            "75-02",
            "75-101",
            "75-12",
            "75-03",
        ):
            vehicule = Vehicule.objects.create(
                proprietaire=proprietaire,
                departement=paris,
                immatriculation="666-666-666",
                modele="Range rover",
                motorisation="essence",
                date_mise_circulation=datetime.date(2020, 5, 1),
                nombre_places=4,
                pmr=True,
                commune_localisation=None,
            )
            vehicule.numero = numero
            vehicule.save()

        resp = self.admin_client.get(
            reverse(
                "vehicules-relais.proprietaire.detail",
                kwargs={"proprietaire_id": proprietaire.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["object_list"].count(), 5)
        self.assertEqual(resp.context["object_list"][0].numero, "75-01")
        self.assertEqual(resp.context["object_list"][1].numero, "75-02")
        self.assertEqual(resp.context["object_list"][2].numero, "75-03")
        self.assertEqual(resp.context["object_list"][3].numero, "75-12")
        self.assertEqual(resp.context["object_list"][4].numero, "75-101")


class TestProprietaireDeleteView(ClientTestCase):
    def test_view(self):
        resp = self.proprietaire_client.post(
            reverse(
                "vehicules-relais.proprietaire.delete",
                kwargs={"proprietaire_id": self.proprietaire.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["form"].errors["__all__"]), 1)

        for vehicule in Vehicule.objects.all():
            vehicule.delete()

        resp = self.proprietaire_client.post(
            reverse(
                "vehicules-relais.proprietaire.delete",
                kwargs={"proprietaire_id": self.proprietaire.id},
            )
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            Proprietaire.objects.filter(id=self.proprietaire.id).count(), 0
        )


class TestProprietaireEditView(ClientTestCase):
    def test_view(self):
        resp = self.proprietaire_client.post(
            reverse(
                "vehicules-relais.proprietaire.edit",
                kwargs={"proprietaire_id": self.proprietaire.id},
            ),
            {
                "nom": "nouveau nom",
                "siret": "99999999999991",
                "telephone": "0600000000",
                "email": "xxxx@yyy.com",
            },
        )
        self.assertEqual(resp.status_code, 302)

        self.proprietaire.refresh_from_db()
        self.assertEqual(self.proprietaire.nom, "nouveau nom")
        self.assertEqual(self.proprietaire.siret, "99999999999991")
        self.assertEqual(self.proprietaire.telephone, "0600000000")
        self.assertEqual(self.proprietaire.email, "xxxx@yyy.com")


class TestProprietaireHistoryView(ClientTestCase):
    def test_view(self):
        resp = self.admin_client.get(
            reverse(
                "vehicules-relais.proprietaire.history",
                kwargs={"proprietaire_id": self.proprietaire.id},
            )
        )
        self.assertEqual(resp.status_code, 200)


class TestProprietaireVehiculeCreateView(ClientTestCase):
    def test_view(self):
        departement = Prefecture.objects.first()
        commune = Commune.objects.first()
        count = Vehicule.objects.count()
        resp = self.proprietaire_client.post(
            reverse(
                "vehicules-relais.proprietaire.vehicule.new",
                kwargs={"proprietaire_id": self.proprietaire.id},
            ),
            {
                "immatriculation": "XXX-YYY",
                "modele": "Peugeot 308",
                "motorisation": "diesel",
                "date_mise_circulation": "2020-11-19",
                "nombre_places": "4",
                "pmr": "off",
                "commune_localisation": commune.id,
                "departement": departement.id,
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Vehicule.objects.count(), count + 1)


class TestProprietaireVehiculeUpdateView(ClientTestCase):
    def test_view(self):
        departement = Prefecture.objects.first()
        vehicule = Vehicule.objects.create(
            proprietaire=self.proprietaire,
            departement=departement,
        )

        resp = self.proprietaire_client.get(
            reverse(
                "vehicules-relais.proprietaire.vehicule.edit",
                kwargs={
                    "proprietaire_id": self.proprietaire.id,
                    "vehicule_numero": vehicule.numero,
                },
            ),
        )
        self.assertEqual(resp.status_code, 200)

        commune = Commune.objects.first()
        resp = self.proprietaire_client.post(
            reverse(
                "vehicules-relais.proprietaire.vehicule.edit",
                kwargs={
                    "proprietaire_id": self.proprietaire.id,
                    "vehicule_numero": vehicule.numero,
                },
            ),
            {
                "immatriculation": "XXX-YYY",
                "modele": "Peugeot 308",
                "motorisation": "diesel",
                "date_mise_circulation": "2020-11-19",
                "nombre_places": "4",
                "pmr": True,
                "commune_localisation": commune.id,
            },
        )
        self.assertEqual(resp.status_code, 302)
        vehicule.refresh_from_db()

        self.assertEqual(vehicule.immatriculation, "XXX-YYY")
        self.assertEqual(vehicule.modele, "Peugeot 308")
        self.assertEqual(vehicule.motorisation, "diesel")
        self.assertEqual(vehicule.date_mise_circulation, datetime.date(2020, 11, 19))
        self.assertEqual(vehicule.nombre_places, 4)
        self.assertTrue(vehicule.pmr)
        self.assertEqual(vehicule.commune_localisation, commune)

        # It is impossible to update the departement of a vehicule once it is
        # created. The field "departement" is ignored.
        other_departement = Prefecture.objects.create(
            numero="94", libelle="Val de Marne"
        )
        resp = self.proprietaire_client.post(
            reverse(
                "vehicules-relais.proprietaire.vehicule.edit",
                kwargs={
                    "proprietaire_id": self.proprietaire.id,
                    "vehicule_numero": vehicule.numero,
                },
            ),
            {
                "immatriculation": "XXX-YYY",
                "modele": "Peugeot 308",
                "motorisation": "diesel",
                "date_mise_circulation": "2020-11-19",
                "nombre_places": "4",
                "pmr": "true",
                "commune_localisation": commune.id,
                "departement": other_departement.id,
            },
        )
        self.assertEqual(resp.status_code, 302)
        vehicule.refresh_from_db()
        self.assertEqual(vehicule.departement, departement)


class TestProprietaireVehiculeDeleteView(ClientTestCase):
    def test_view(self):
        departement = Prefecture.objects.first()
        vehicule = Vehicule.objects.create(
            proprietaire=self.proprietaire,
            departement=departement,
        )

        resp = self.proprietaire_client.get(
            reverse(
                "vehicules-relais.proprietaire.vehicule.delete",
                kwargs={
                    "proprietaire_id": self.proprietaire.id,
                    "vehicule_numero": vehicule.numero,
                },
            )
        )
        self.assertEqual(resp.status_code, 200)

        resp = self.proprietaire_client.post(
            reverse(
                "vehicules-relais.proprietaire.vehicule.delete",
                kwargs={
                    "proprietaire_id": self.proprietaire.id,
                    "vehicule_numero": vehicule.numero,
                },
            )
        )
        self.assertEqual(resp.status_code, 302)
        vehicule.refresh_from_db()
        self.assertIsNotNone(vehicule.deleted_at)

    def test_view_as_prefecture(self):
        prefecture_client, prefecture_user = self.create_client()
        departement = Prefecture.objects.first()
        administrator = ADSManagerAdministrator.objects.create(prefecture=departement)
        DemandeGestionPrefecture.objects.create(
            user=prefecture_user,
            administrator=administrator,
            statut=DemandeGestionPrefecture.ACCEPTE,
            accepted_at=datetime.date.today(),
        )
        vehicule = Vehicule.objects.create(
            proprietaire=self.proprietaire,
            departement=departement,
        )

        resp = prefecture_client.get(
            reverse(
                "vehicules-relais.proprietaire.vehicule.delete",
                kwargs={
                    "proprietaire_id": self.proprietaire.id,
                    "vehicule_numero": vehicule.numero,
                },
            )
        )
        self.assertEqual(resp.status_code, 200)

        resp = prefecture_client.post(
            reverse(
                "vehicules-relais.proprietaire.vehicule.delete",
                kwargs={
                    "proprietaire_id": self.proprietaire.id,
                    "vehicule_numero": vehicule.numero,
                },
            )
        )
        self.assertEqual(resp.status_code, 302)
        vehicule.refresh_from_db()
        self.assertIsNotNone(vehicule.deleted_at)


class TestProprietaireVehiculeRecepisseView(ClientTestCase):
    def test_view(self):
        departement = Prefecture.objects.first()
        vehicule = Vehicule.objects.create(
            proprietaire=self.proprietaire,
            departement=departement,
        )
        resp = self.admin_client.get(
            reverse(
                "vehicules-relais.proprietaire.vehicule.recepisse",
                kwargs={
                    "proprietaire_id": self.proprietaire.id,
                    "vehicule_numero": vehicule.numero,
                },
            )
        )
        self.assertEqual(resp.status_code, 200)

        pdf = io.BytesIO(resp.content)
        reader = PdfReader(pdf)
        # Make sure there are only 2 pages in the PDF generated
        self.assertEqual(len(reader.pages), 2)
