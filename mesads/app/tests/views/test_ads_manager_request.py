from unittest.mock import patch

from django.contrib import messages
from django.core import mail
from django.urls import reverse

from mesads.app.models import (
    ADSManagerRequest,
    Notification,
)
from mesads.fradm.models import EPCI, Prefecture
from mesads.unittest import ClientTestCase


class TestADSManagerRequestView(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.initial_ads_managers_count = ADSManagerRequest.objects.count()

    def test_permissions(self):
        for client_name, client, expected_status in (
            ("anonymous", self.anonymous_client, 302),
            ("auth", self.auth_client, 200),
            ("ads_manager 35", self.client_gestionnaire, 200),
        ):
            with self.subTest(client_name=client_name, expected_status=expected_status):
                resp = client.get(reverse("app.ads-manager.demande_gestion_ads"))
                self.assertEqual(resp.status_code, expected_status)

    def test_create_request_invalid_id(self):
        """Provide the id of a non-existing object."""
        resp = self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"), {"commune": 9999}
        )
        self.assertEqual(len(resp.context["form"].errors["__all__"]), 1)

    def test_create_request_commune(self):
        resp = self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"commune": self.commune.id, "is_ads_manager": "on"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            ADSManagerRequest.objects.count(), self.initial_ads_managers_count + 1
        )

        # Make sure django message is in the next request
        resp = self.auth_client.get(reverse("app.ads-manager.demande_gestion_ads"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["messages"]), 1)
        self.assertEqual(list(resp.context["messages"])[0].level, messages.SUCCESS)

        # If there is a ADSManagerAdministrator related to the commune,
        # an email is sent for each member.
        # The base class ClientTestCase configures Melesse to be managed
        # by the ADSManagerAdministrator entry of
        # l'Ille-et-Vilaine.
        self.assertEqual(len(mail.outbox), 1)

        #
        # If we send the same request,
        # a warning message is displayed and no email is sent.
        #
        resp = self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"commune": self.commune.id, "is_ads_manager": "on"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            ADSManagerRequest.objects.count(), self.initial_ads_managers_count + 1
        )

        # Check warning message
        resp = self.auth_client.get(reverse("app.ads-manager.demande_gestion_ads"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["messages"]), 1)
        self.assertEqual(list(resp.context["messages"])[0].level, messages.WARNING)
        # No new email
        self.assertEqual(len(mail.outbox), 1)

    def test_create_verifie_le_siret(self):
        self.auth_user.proconnect_siret = "21350173400012"
        self.auth_user.save()

        with patch(
            "mesads.app.views.ads_manager_request.verifier_siret_demande"
        ) as mock:
            self.auth_client.post(
                reverse("app.ads-manager.demande_gestion_ads"),
                {"commune": self.commune.id, "is_ads_manager": "on"},
            )
            # Demande existante : pas de nouvelle vérification.
            self.auth_client.post(
                reverse("app.ads-manager.demande_gestion_ads"),
                {"commune": self.commune.id, "is_ads_manager": "on"},
            )

        demande = ADSManagerRequest.objects.get(user=self.auth_user)
        self.assertEqual(demande.siret_proconnect, "21350173400012")
        mock.assert_called_once_with(demande)

    def test_create_commune_notification_false(self):
        """The ADSManagerAdministrator of self.commune is linked to the
        user user_prefecture, which has a Notification object
        set to False: no email should be sent when a request is made."""
        Notification.objects.create(
            user=self.user_prefecture,
            ads_manager_requests=False,
        )
        self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"commune": self.commune.id, "is_ads_manager": "on"},
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_create_commune_notification_true(self):
        """The ADSManagerAdministrator of self.commune is linked to the
        user user_prefecture, which has a Notification object
        set to False: an email should be sent when a request is made."""
        Notification.objects.create(
            user=self.user_prefecture,
            ads_manager_requests=True,
        )
        self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"commune": self.commune.id, "is_ads_manager": "on"},
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_create_commune_notification_empty(self):
        """
        The ADSManagerAdministrator of self.commune is linked to the
        user user_prefecture,
        but no Notification is linked to the user.
        By default, we should send an email.
        """
        self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"commune": self.commune.id, "is_ads_manager": "on"},
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_create_request_epci(self):
        epci = EPCI.objects.first()
        resp = self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"epci": epci.id, "is_ads_manager": "on"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            ADSManagerRequest.objects.count(), self.initial_ads_managers_count + 1
        )

        # Make sure django message is in the next request
        resp = self.auth_client.get(reverse("app.ads-manager.demande_gestion_ads"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["messages"]), 1)
        self.assertEqual(list(resp.context["messages"])[0].level, messages.SUCCESS)

        #
        # If we send the same request,
        # no object is created and a warning message is displayed.
        #
        resp = self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"epci": epci.id, "is_ads_manager": "on"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            ADSManagerRequest.objects.count(), self.initial_ads_managers_count + 1
        )

        resp = self.auth_client.get(reverse("app.ads-manager.demande_gestion_ads"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["messages"]), 1)
        self.assertEqual(list(resp.context["messages"])[0].level, messages.WARNING)

    def test_create_request_prefecture(self):
        prefecture = Prefecture.objects.first()
        resp = self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"prefecture": prefecture.id, "is_ads_manager": "on"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            ADSManagerRequest.objects.count(), self.initial_ads_managers_count + 1
        )

        # Make sure django message is in the next request
        resp = self.auth_client.get(reverse("app.ads-manager.demande_gestion_ads"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["messages"]), 1)
        self.assertEqual(list(resp.context["messages"])[0].level, messages.SUCCESS)

        #
        # If we send the same request,
        # no object is created and a warning message is displayed.
        #
        resp = self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"prefecture": prefecture.id, "is_ads_manager": "on"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            ADSManagerRequest.objects.count(), self.initial_ads_managers_count + 1
        )

        # Make sure django message is in the next request
        resp = self.auth_client.get(reverse("app.ads-manager.demande_gestion_ads"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["messages"]), 1)
        self.assertEqual(list(resp.context["messages"])[0].level, messages.WARNING)

    def test_create_request_commune_no_is_ads_manager(self):
        """Test to create a request, but is_ads_manager is not checked."""
        resp = self.auth_client.post(
            reverse("app.ads-manager.demande_gestion_ads"),
            {"commune": self.commune.id},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("is_ads_manager", resp.context["form"].errors)
