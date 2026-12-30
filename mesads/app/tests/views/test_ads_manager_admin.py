from datetime import date, datetime, timedelta
from http import HTTPStatus

import pytest
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.core import mail
from django.urls import reverse

from mesads.app.models import (
    ADS,
    ADSManager,
    ADSManagerRequest,
    DemandeGestionPrefecture,
    EntreeRegistreTransaction,
    InscriptionListeAttente,
)
from mesads.fradm.models import Aeroport
from mesads.unittest import ClientTestCase
from mesads.users.models import PermissionAuditEntry

from ..factories import (
    ADSFactory,
    ADSManagerFactory,
    DemandeGestionPrefectureFactory,
    InscriptionListeAttenteFactory,
)


class TestADSManagerAdminRequestsView(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.ads_manager_request = ADSManagerRequest.objects.create(
            user=self.create_user(),
            ads_manager=self.ads_manager_commune,
            statut=ADSManagerRequest.EN_ATTENTE,
        )

    def test_permissions(self):
        url = reverse(
            "app.ads-manager-admin.requests",
            kwargs={"prefecture_id": self.ads_manager_administrator.prefecture_id},
        )
        for client_name, client, expected_status in (
            ("admin", self.admin_client, 200),
            ("anonymous", self.anonymous_client, 404),
            ("auth", self.auth_client, 404),
            ("ads_manager 35", self.client_gestionnaire, 404),
            ("ads_manager_admin 35", self.client_prefecture, 200),
        ):
            with self.subTest(client_name=client_name, expected_status=expected_status):
                resp = client.get(url)
                self.assertEqual(resp.status_code, expected_status)

    def test_sort(self):
        for ads_manager in ADSManager.objects.all():
            ADSManagerRequest.objects.create(
                user=self.create_user(),
                ads_manager=ads_manager,
                statut=ADSManagerRequest.EN_ATTENTE,
            )
        resp = self.client_prefecture.get(
            reverse(
                "app.ads-manager-admin.requests",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture_id},
            ),
        )
        self.assertEqual(resp.status_code, 200)

        resp = self.client_prefecture.get(
            reverse(
                "app.ads-manager-admin.requests",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture_id},
            ),
            {"sort": "name"},
        )
        self.assertEqual(resp.status_code, 200)

    def test_affichage_verification_siret(self):
        url = reverse(
            "app.ads-manager-admin.requests",
            kwargs={"prefecture_id": self.ads_manager_administrator.prefecture_id},
        )

        resp = self.client_prefecture.get(url)
        self.assertContains(resp, "Non transmis")
        self.assertContains(resp, "Vérification en cours")

        self.ads_manager_request.siret_proconnect = "21350173400012"
        self.ads_manager_request.verification_siret = (
            ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT
        )
        self.ads_manager_request.verification_siret_details = {
            "motif": "Établissement situé à RENNES (35238).",
            "denomination": "COMMUNE DE RENNES",
        }
        self.ads_manager_request.save()

        resp = self.client_prefecture.get(url)
        self.assertContains(resp, "21350173400012")
        self.assertContains(resp, "COMMUNE DE RENNES")
        self.assertContains(resp, "fr-badge--warning")
        self.assertContains(resp, "Établissement situé à RENNES (35238).")

        # Le résultat reste affiché une fois la demande traitée.
        self.ads_manager_request.statut = ADSManagerRequest.ACCEPTE
        self.ads_manager_request.save()

        resp = self.client_prefecture.get(url)
        self.assertContains(resp, "fr-badge--warning")
        self.assertContains(resp, "Établissement situé à RENNES (35238).")

    def test_pas_de_verification_siret_pour_les_prefectures_et_aeroports(self):
        url = reverse(
            "app.ads-manager-admin.requests",
            kwargs={"prefecture_id": self.ads_manager_administrator.prefecture_id},
        )
        nb_en_cours = (
            self.client_prefecture.get(url)
            .content.decode()
            .count("Vérification en cours")
        )
        self.ads_manager_request.siret_proconnect = "21350173400012"

        aeroport = Aeroport.objects.create(name="Rennes", departement="35")
        for ads_manager in (
            self.ads_manager_prefecture,
            ADSManagerFactory(
                for_object=aeroport,
                administrator=self.ads_manager_administrator,
            ),
        ):
            with self.subTest(ads_manager=str(ads_manager)):
                self.ads_manager_request.ads_manager = ads_manager
                self.ads_manager_request.save()

                resp = self.client_prefecture.get(url)
                self.assertNotContains(resp, "21350173400012")
                self.assertContains(
                    resp, "Vérification en cours", count=nb_en_cours - 1
                )


class TestExportPrefecture(ClientTestCase):
    def test_permissions(self):
        url = reverse(
            "app.exports.prefecture",
            kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
        )
        for client_name, client, expected_status in (
            ("admin", self.admin_client, 200),
            ("anonymous", self.anonymous_client, 404),
            ("auth", self.auth_client, 404),
            ("ads_manager 35", self.client_gestionnaire, 404),
            ("ads_manager_admin 35", self.client_prefecture, 200),
        ):
            with self.subTest(client_name=client_name, expected_status=expected_status):
                resp = client.get(url)
                self.assertEqual(resp.status_code, expected_status)

    def test_get_404(self):
        resp = self.client_prefecture.get(
            reverse("app.exports.prefecture", kwargs={"prefecture_id": 9999})
        )
        self.assertEqual(resp.status_code, 404)

    def test_export(self):
        ADS.objects.create(
            number="1",
            ads_manager=self.ads_manager_commune,
            accepted_cpam=True,
            ads_in_use=True,
        )
        ADS.objects.create(
            number="2",
            ads_manager=self.ads_manager_commune,
            ads_in_use=True,
        )
        ADS.objects.create(
            number="3",
            ads_manager=self.ads_manager_commune,
            ads_creation_date=datetime.now().date(),
            ads_in_use=True,
        )

        resp = self.client_prefecture.get(
            reverse(
                "app.exports.prefecture",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.headers["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_export_no_ads_declared(self):
        """Similar to test_export, but with no_ads_declared for the ADSManager."""
        self.ads_manager_commune.no_ads_declared = True
        self.ads_manager_commune.save()

        ADS.objects.create(
            number="1",
            ads_manager=self.ads_manager_commune,
            accepted_cpam=True,
            ads_in_use=True,
        )
        resp = self.client_prefecture.get(
            reverse(
                "app.exports.prefecture",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.headers["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_export_epci_delegate(self):
        """Similar to test_export, but with epci_delegate for the ADSManager."""
        self.ads_manager_commune.epci_delegate = self.epci
        self.ads_manager_commune.save()

        ADS.objects.create(
            number="1",
            ads_manager=self.ads_manager_commune,
            accepted_cpam=True,
            ads_in_use=True,
        )
        resp = self.client_prefecture.get(
            reverse(
                "app.exports.prefecture",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.headers["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )


class TestADSManagerAdminUpdatesView(ClientTestCase):
    def test_updates(self):
        resp = self.client_prefecture.get(
            reverse(
                "app.ads-manager-admin.updates",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["updates"], [])

        # Create ADS, and update it
        ads = ADS.objects.create(
            number="12346", ads_manager=self.ads_manager_commune, ads_in_use=True
        )
        resp = self.client_gestionnaire.post(
            reverse(
                "app.ads.detail",
                kwargs={"manager_id": self.ads_manager_commune.id, "ads_id": ads.id},
            ),
            {
                "number": ads.id,
                "certify": "true",
                "ads_in_use": "false",
            },
        )
        self.assertEqual(resp.status_code, 302)

        resp = self.client_prefecture.get(
            reverse(
                "app.ads-manager-admin.updates",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["updates"]), 1)
        self.assertEqual(len(resp.context["updates"][0]["history_entries"]), 1)

        # # Update the same ADS again
        resp = self.client_gestionnaire.post(
            reverse(
                "app.ads.detail",
                kwargs={"manager_id": self.ads_manager_commune.id, "ads_id": ads.id},
            ),
            {
                "number": ads.id,
                "certify": "true",
                "ads_in_use": "true",
            },
        )
        self.assertEqual(resp.status_code, 302)

        resp = self.client_prefecture.get(
            reverse(
                "app.ads-manager-admin.updates",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
            )
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["updates"]), 1)
        self.assertEqual(len(resp.context["updates"][0]["history_entries"]), 2)


class TestADSManagerAdminListeAttenteUpdatesView(ClientTestCase):
    def get_url(self):
        return reverse(
            "app.ads-manager-admin.updates_liste_attente",
            kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
        )

    def test_permissions(self):
        resp = self.client_gestionnaire.get(self.get_url())
        self.assertNotEqual(resp.status_code, HTTPStatus.OK)

    def test_updates(self):
        resp = self.client_prefecture.get(self.get_url())
        self.assertEqual(resp.status_code, HTTPStatus.OK)
        self.assertEqual(resp.context["updates"], [])

        inscription = InscriptionListeAttenteFactory(
            ads_manager=self.ads_manager_commune
        )
        # Inscription d'une autre préfecture : ne doit pas apparaître
        InscriptionListeAttenteFactory()

        # Créée sans passer par une vue : pas d'historique enregistré
        resp = self.client_prefecture.get(self.get_url())
        self.assertEqual(len(resp.context["updates"]), 1)
        self.assertEqual(resp.context["updates"][0]["inscription"], inscription)
        self.assertEqual(resp.context["updates"][0]["history_entries"], [])

        # Modification via la vue : une version est enregistrée
        today = date.today()
        resp = self.client_gestionnaire.post(
            reverse(
                "app.liste_attente_inscription_update",
                kwargs={
                    "manager_id": self.ads_manager_commune.id,
                    "inscription_id": inscription.id,
                },
            ),
            {
                "numero": inscription.numero,
                "nom": "Doe",
                "prenom": "John",
                "numero_licence": "1234ABCD",
                "numero_telephone": "0606060606",
                "email": "john.doe@test.com",
                "adresse": "10 Rue du test",
                "date_depot_inscription": today - relativedelta(years=2),
                "date_dernier_renouvellement": today - relativedelta(months=3),
            },
        )
        self.assertEqual(resp.status_code, HTTPStatus.FOUND)

        resp = self.client_prefecture.get(self.get_url())
        history_entries = resp.context["updates"][0]["history_entries"]
        self.assertEqual(len(history_entries), 1)
        self.assertEqual(history_entries[0]["user_email"], self.user_gestionnaire.email)

        # Archivage : l'inscription reste affichée, avec une version de plus
        resp = self.client_gestionnaire.post(
            reverse(
                "app.liste_attente_inscription_archivage",
                kwargs={
                    "manager_id": self.ads_manager_commune.id,
                    "inscription_id": inscription.id,
                },
            ),
            {
                "nom": "Doe",
                "prenom": "John",
                "numero_licence": "1234ABCD",
                "motif_archivage": InscriptionListeAttente.DEMANDE_CANDIDAT,
                "commentaire": "",
            },
        )
        self.assertEqual(resp.status_code, HTTPStatus.FOUND)

        resp = self.client_prefecture.get(self.get_url())
        self.assertEqual(len(resp.context["updates"]), 1)
        self.assertIsNotNone(resp.context["updates"][0]["inscription"].deleted_at)
        self.assertEqual(len(resp.context["updates"][0]["history_entries"]), 2)
        self.assertContains(resp, "Archivée")


class TestADSManagerAdminRegistreTransactionsUpdatesView(ClientTestCase):
    def get_url(self):
        return reverse(
            "app.ads-manager-admin.updates_registre_transactions",
            kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
        )

    def test_permissions(self):
        resp = self.client_gestionnaire.get(self.get_url())
        self.assertNotEqual(resp.status_code, HTTPStatus.OK)

    def test_updates(self):
        resp = self.client_prefecture.get(self.get_url())
        self.assertEqual(resp.status_code, HTTPStatus.OK)
        self.assertEqual(resp.context["updates"], [])

        ads = ADSFactory(
            number="12346", ads_manager=self.ads_manager_commune, ads_in_use=True
        )
        entree = EntreeRegistreTransaction.objects.create(
            ads=ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )
        # Entrée d'une autre préfecture : ne doit pas apparaître
        other_ads = ADSFactory(
            number="1",
            ads_in_use=True,
        )
        EntreeRegistreTransaction.objects.create(ads=other_ads)

        resp = self.client_prefecture.get(self.get_url())
        self.assertEqual(len(resp.context["updates"]), 1)
        self.assertEqual(resp.context["updates"][0]["entree"], entree)
        self.assertEqual(
            resp.context["updates"][0]["ads_manager"], self.ads_manager_commune
        )
        self.assertEqual(resp.context["updates"][0]["history_entries"], [])

        # Archivage via la vue : l'entrée reste affichée, avec son auteur
        resp = self.client_gestionnaire.post(
            reverse(
                "app.transaction-archivage",
                kwargs={
                    "manager_id": self.ads_manager_commune.id,
                    "entree_id": entree.id,
                },
            )
        )
        self.assertEqual(resp.status_code, HTTPStatus.FOUND)

        resp = self.client_prefecture.get(self.get_url())
        self.assertEqual(len(resp.context["updates"]), 1)
        history_entries = resp.context["updates"][0]["history_entries"]
        self.assertEqual(len(history_entries), 1)
        self.assertEqual(history_entries[0]["user_email"], self.user_gestionnaire.email)
        self.assertContains(resp, "Archivée")


class TestAdsManagerAdministratorView(ClientTestCase):
    def test_get_context(self):
        response = self.client_prefecture.get(
            reverse(
                "app.ads-manager-admin.gestionnaires",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
            )
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            set([m.id for m in response.context["ads_managers"]]),
            set(
                ADSManager.objects.filter(
                    administrator=self.ads_manager_administrator
                ).values_list("id", flat=True)
            ),
        )

    def test_post_to_become_gestionnaire(self):
        response = self.client_prefecture.post(
            reverse(
                "app.ads-manager-admin.gestionnaires",
                kwargs={"prefecture_id": self.ads_manager_administrator.prefecture.id},
            ),
            data={"ads_manager_id": self.ads_manager_commune.id},
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(
            ADSManagerRequest.objects.filter(
                user=self.user_prefecture,
                ads_manager=self.ads_manager_commune,
                statut=ADSManagerRequest.ACCEPTE,
            ).count(),
            1,
        )

        entry = PermissionAuditEntry.objects.get(target_user=self.user_prefecture)
        self.assertEqual(entry.action, PermissionAuditEntry.Action.ADS_MANAGER_GRANTED)
        self.assertEqual(entry.actor, self.user_prefecture)


class TestDemandeGestionPrefecture(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.client, self.user = self.create_client()
        self.administrator = self.ads_manager_administrator
        self.prefecture = self.ads_manager_administrator.prefecture

    def test_get_page_demande_gestion_prefecture(self):
        response = self.client.get(
            reverse("app.ads-manager-admin.demande_gestion_prefecture")
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTemplateUsed(
            response, "pages/ads_register/demande_gestion_prefecture.html"
        )

    def test_post_page_demande_gestion_prefecture(self):
        assert (
            DemandeGestionPrefecture.objects.filter(
                user=self.user, administrator=self.administrator
            ).count()
            == 0
        )
        response = self.client.post(
            reverse("app.ads-manager-admin.demande_gestion_prefecture"),
            {
                "administrator": self.administrator.id,
                "statut_user": "Agent de contrôle",
            },
        )
        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.homepage",
            ),
            status_code=HTTPStatus.FOUND,
            target_status_code=HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        assert (
            DemandeGestionPrefecture.objects.filter(
                user=self.user, administrator=self.administrator
            ).count()
            == 1
        )

        self.assertEqual(len(mail.outbox), 1)

        email = mail.outbox[0]

        self.assertEqual(
            email.subject, f"Mes ADS : Demande d'accès préfecture de {self.user.email}"
        )
        self.assertEqual(email.to, [settings.MESADS_CONTACT_EMAIL])


# --- ADSManagerRequestsChangeView ---------------------------------------------


@pytest.fixture
def administrateur_client(ads_manager_administrator, user_factory, client_factory):
    """Client connecté en tant que gestionnaire de la préfecture."""
    administrateur = user_factory()
    DemandeGestionPrefectureFactory(
        user=administrateur,
        administrator=ads_manager_administrator,
        statut=DemandeGestionPrefecture.ACCEPTE,
    )
    return client_factory(administrateur)


@pytest.fixture
def demande_factory(
    ads_manager_administrator, ads_manager_factory, ads_manager_request_factory
):
    """Demande d'accès sur une administration de la préfecture du fixture
    ads_manager_administrator."""

    def _demande_factory(**kwargs):
        return ads_manager_request_factory(
            manager_=ads_manager_factory(administrator=ads_manager_administrator),
            **kwargs,
        )

    return _demande_factory


def url_change(demande, action):
    return reverse(
        "app.ads-manager-admin-request-change",
        kwargs={
            "prefecture_id": demande.ads_manager.administrator.prefecture_id,
            "ads_manager_request_id": demande.id,
            "action": action,
        },
    )


def audit_entries(user):
    return list(
        PermissionAuditEntry.objects.filter(target_user=user).order_by(
            "created_at", "pk"
        )
    )


def assert_audit_entry(demande, action, ads_manager_administrator):
    """Vérifie qu'une unique entrée `action` a été journalisée pour la demande,
    avec pour auteur le gestionnaire de préfecture connecté."""
    [entry] = audit_entries(demande.user)
    assert entry.action == action
    assert entry.actor.demandes_gestion_prefecture.filter(
        administrator=ads_manager_administrator
    ).exists()
    assert entry.details["ads_manager_request_id"] == demande.id
    assert entry.details["ads_manager_id"] == demande.ads_manager_id
    return entry


def url_liste(ads_manager_administrator):
    return reverse(
        "app.ads-manager-admin.requests",
        kwargs={"prefecture_id": ads_manager_administrator.prefecture_id},
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "statut", [ADSManagerRequest.EN_ATTENTE, ADSManagerRequest.REFUSE]
)
def test_change_autoriser(
    administrateur_client,
    ads_manager_administrator,
    demande_factory,
    mailoutbox,
    statut,
):
    demande = demande_factory(statut=statut)

    response = administrateur_client.post(url_change(demande, "autoriser"))

    assert response.status_code == 302
    assert response.url == url_liste(ads_manager_administrator)
    demande.refresh_from_db()
    assert demande.statut == ADSManagerRequest.ACCEPTE
    assert demande.accepted_at == date.today()
    assert demande.expire_at == date.today() + relativedelta(years=2)
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [demande.user.email]
    entry = assert_audit_entry(
        demande,
        PermissionAuditEntry.Action.ADS_MANAGER_GRANTED,
        ads_manager_administrator,
    )
    assert entry.details["expire_at"] == demande.expire_at.isoformat()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "statut", [ADSManagerRequest.ACCEPTE, ADSManagerRequest.EXPIRE]
)
def test_change_autoriser_statut_invalide(
    administrateur_client, demande_factory, mailoutbox, statut
):
    demande = demande_factory(statut=statut)

    response = administrateur_client.post(url_change(demande, "autoriser"))

    assert response.status_code == 400
    demande.refresh_from_db()
    assert demande.statut == statut
    assert len(mailoutbox) == 0
    assert audit_entries(demande.user) == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "statut, action_journalisee",
    [
        (ADSManagerRequest.EN_ATTENTE, PermissionAuditEntry.Action.ADS_MANAGER_REFUSED),
        (ADSManagerRequest.EXPIRE, PermissionAuditEntry.Action.ADS_MANAGER_REFUSED),
        (ADSManagerRequest.ACCEPTE, PermissionAuditEntry.Action.ADS_MANAGER_REVOKED),
    ],
)
def test_change_refuser(
    administrateur_client,
    ads_manager_administrator,
    demande_factory,
    mailoutbox,
    statut,
    action_journalisee,
):
    demande = demande_factory(statut=statut)

    response = administrateur_client.post(url_change(demande, "refuser"))

    assert response.status_code == 302
    assert response.url == url_liste(ads_manager_administrator)
    demande.refresh_from_db()
    assert demande.statut == ADSManagerRequest.REFUSE
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [demande.user.email]
    assert_audit_entry(demande, action_journalisee, ads_manager_administrator)


@pytest.mark.django_db
def test_change_renouveler_acceptee_bientot_expiree(
    administrateur_client, ads_manager_administrator, demande_factory, mailoutbox
):
    expire_at = date.today() + timedelta(days=15)
    demande = demande_factory(
        statut=ADSManagerRequest.ACCEPTE,
        expire_at=expire_at,
        demande_renouvellement=True,
        notified=True,
    )

    response = administrateur_client.post(url_change(demande, "renouveler"))

    assert response.status_code == 302
    assert response.url == url_liste(ads_manager_administrator)
    demande.refresh_from_db()
    assert demande.statut == ADSManagerRequest.ACCEPTE
    # Les droits sont prolongés à partir de la date d'expiration actuelle
    assert demande.expire_at == expire_at + relativedelta(years=2)
    assert demande.last_renew == date.today()
    assert demande.demande_renouvellement is False
    assert demande.notified is False
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [demande.user.email]
    entry = assert_audit_entry(
        demande,
        PermissionAuditEntry.Action.ADS_MANAGER_RENEWED,
        ads_manager_administrator,
    )
    assert entry.details["previous_statut"] == ADSManagerRequest.ACCEPTE
    assert entry.details["previous_expire_at"] == expire_at.isoformat()
    assert entry.details["expire_at"] == demande.expire_at.isoformat()


@pytest.mark.django_db
def test_change_renouveler_expiree(
    administrateur_client, ads_manager_administrator, demande_factory
):
    expire_at = date.today() - timedelta(days=30)
    demande = demande_factory(
        statut=ADSManagerRequest.EXPIRE,
        expire_at=expire_at,
        demande_renouvellement=True,
        notified=True,
    )

    response = administrateur_client.post(url_change(demande, "renouveler"))

    assert response.status_code == 302
    demande.refresh_from_db()
    assert demande.statut == ADSManagerRequest.ACCEPTE
    # Une demande expirée repart de la date du jour, pas de l'ancienne expiration
    assert demande.expire_at == date.today() + relativedelta(years=2)
    assert demande.last_renew == date.today()
    assert demande.demande_renouvellement is False
    assert demande.notified is False
    entry = assert_audit_entry(
        demande,
        PermissionAuditEntry.Action.ADS_MANAGER_RENEWED,
        ads_manager_administrator,
    )
    assert entry.details["previous_statut"] == ADSManagerRequest.EXPIRE
    assert entry.details["previous_expire_at"] == expire_at.isoformat()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "statut, expire_dans_jours, demande_renouvellement",
    [
        # Pas de demande de renouvellement de l'utilisateur
        (ADSManagerRequest.ACCEPTE, 15, False),
        (ADSManagerRequest.EXPIRE, -30, False),
        # Acceptée mais expiration trop lointaine : pas encore renouvelable
        (ADSManagerRequest.ACCEPTE, 365, True),
        # Statuts non renouvelables
        (ADSManagerRequest.EN_ATTENTE, None, True),
        (ADSManagerRequest.REFUSE, None, True),
    ],
)
def test_change_renouveler_invalide(
    administrateur_client,
    demande_factory,
    statut,
    expire_dans_jours,
    demande_renouvellement,
):
    expire_at = (
        date.today() + timedelta(days=expire_dans_jours)
        if expire_dans_jours is not None
        else None
    )
    demande = demande_factory(
        statut=statut,
        expire_at=expire_at,
        demande_renouvellement=demande_renouvellement,
    )

    response = administrateur_client.post(url_change(demande, "renouveler"))

    assert response.status_code == 400
    demande.refresh_from_db()
    assert demande.statut == statut
    assert demande.expire_at == expire_at
    assert demande.last_renew is None
    assert audit_entries(demande.user) == []


@pytest.mark.django_db
def test_change_action_invalide(administrateur_client, demande_factory):
    demande = demande_factory(statut=ADSManagerRequest.EN_ATTENTE)

    response = administrateur_client.post(url_change(demande, "xxx"))

    assert response.status_code == 400
    demande.refresh_from_db()
    assert demande.statut == ADSManagerRequest.EN_ATTENTE


@pytest.mark.django_db
def test_change_demande_inexistante(administrateur_client, ads_manager_administrator):
    url = reverse(
        "app.ads-manager-admin-request-change",
        kwargs={
            "prefecture_id": ads_manager_administrator.prefecture_id,
            "ads_manager_request_id": 999999,
            "action": "autoriser",
        },
    )

    response = administrateur_client.post(url)

    assert response.status_code == 404


@pytest.mark.django_db
def test_change_demande_autre_prefecture(
    administrateur_client,
    ads_manager_administrator,
    ads_manager_request_factory,
):
    """Un gestionnaire de préfecture ne peut pas modifier une demande d'une autre
    préfecture en mettant son propre prefecture_id dans l'URL."""
    demande_autre_prefecture = ads_manager_request_factory(
        statut=ADSManagerRequest.EN_ATTENTE
    )
    url = reverse(
        "app.ads-manager-admin-request-change",
        kwargs={
            "prefecture_id": ads_manager_administrator.prefecture_id,
            "ads_manager_request_id": demande_autre_prefecture.id,
            "action": "autoriser",
        },
    )

    response = administrateur_client.post(url)

    assert response.status_code == 404
    demande_autre_prefecture.refresh_from_db()
    assert demande_autre_prefecture.statut == ADSManagerRequest.EN_ATTENTE


@pytest.mark.django_db
def test_change_permissions(client, client_factory, user_factory, demande_factory):
    demande = demande_factory(statut=ADSManagerRequest.EN_ATTENTE)
    url = url_change(demande, "autoriser")

    # Anonyme
    assert client.post(url).status_code == 404
    # Utilisateur connecté sans droit sur la préfecture
    assert client_factory(user_factory()).post(url).status_code == 404
    # Le demandeur lui-même ne peut pas valider sa propre demande
    assert client_factory(demande.user).post(url).status_code == 404

    demande.refresh_from_db()
    assert demande.statut == ADSManagerRequest.EN_ATTENTE


@pytest.mark.django_db
def test_change_get_non_autorise(administrateur_client, demande_factory):
    demande = demande_factory(statut=ADSManagerRequest.EN_ATTENTE)

    response = administrateur_client.get(url_change(demande, "autoriser"))

    assert response.status_code == 405


# --- Boutons d'action dans ads_manager_admin_requests.html -------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "statut, expire_dans_jours, demande_renouvellement, actions_attendues",
    [
        (ADSManagerRequest.EN_ATTENTE, None, False, {"autoriser", "refuser"}),
        (ADSManagerRequest.REFUSE, None, False, {"autoriser"}),
        (ADSManagerRequest.ACCEPTE, 365, False, {"refuser"}),
        (ADSManagerRequest.ACCEPTE, 365, True, {"refuser"}),
        (ADSManagerRequest.ACCEPTE, 15, False, {"refuser"}),
        (ADSManagerRequest.ACCEPTE, 15, True, {"refuser", "renouveler"}),
        (ADSManagerRequest.EXPIRE, -30, False, set()),
        (ADSManagerRequest.EXPIRE, -30, True, {"renouveler"}),
    ],
)
def test_liste_boutons_actions(
    administrateur_client,
    ads_manager_administrator,
    demande_factory,
    statut,
    expire_dans_jours,
    demande_renouvellement,
    actions_attendues,
):
    expire_at = (
        date.today() + timedelta(days=expire_dans_jours)
        if expire_dans_jours is not None
        else None
    )
    demande = demande_factory(
        statut=statut,
        expire_at=expire_at,
        demande_renouvellement=demande_renouvellement,
    )

    response = administrateur_client.get(url_liste(ads_manager_administrator))

    assert response.status_code == 200
    content = response.content.decode()
    for action in ("autoriser", "refuser", "renouveler"):
        assert (url_change(demande, action) in content) == (
            action in actions_attendues
        ), action
    if expire_at:
        assert expire_at.strftime("%d/%m/%Y") in content


@pytest.mark.django_db
def test_liste_filtre_id(
    administrateur_client, ads_manager_administrator, demande_factory
):
    demande = demande_factory(statut=ADSManagerRequest.EN_ATTENTE)
    autre_demande = demande_factory(statut=ADSManagerRequest.EN_ATTENTE)

    response = administrateur_client.get(
        url_liste(ads_manager_administrator), {"id": demande.id}
    )

    assert response.status_code == 200
    assert list(response.context["ads_manager_requests"]) == [demande]
    assert response.context["selected_id"] == str(demande.id)
    assert autre_demande not in response.context["ads_manager_requests"]


@pytest.mark.django_db
def test_liste_filtre_id_autre_prefecture(
    administrateur_client, ads_manager_administrator, ads_manager_request_factory
):
    demande_autre_prefecture = ads_manager_request_factory(
        statut=ADSManagerRequest.EN_ATTENTE
    )

    response = administrateur_client.get(
        url_liste(ads_manager_administrator), {"id": demande_autre_prefecture.id}
    )

    assert response.status_code == 200
    assert list(response.context["ads_manager_requests"]) == []


@pytest.mark.django_db
@pytest.mark.parametrize("valeur", ["", "abc", "-1"])
def test_liste_filtre_id_invalide_ignore(
    administrateur_client, ads_manager_administrator, demande_factory, valeur
):
    demandes = {
        demande_factory(statut=ADSManagerRequest.EN_ATTENTE),
        demande_factory(statut=ADSManagerRequest.EN_ATTENTE),
    }

    response = administrateur_client.get(
        url_liste(ads_manager_administrator), {"id": valeur}
    )

    assert response.status_code == 200
    assert set(response.context["ads_manager_requests"]) == demandes
    assert "selected_id" not in response.context
