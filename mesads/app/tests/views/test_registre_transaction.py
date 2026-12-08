import http
import logging
from datetime import date
from unittest.mock import patch

from django.urls import reverse
from django.utils import timezone

from mesads.app.models import EntreeRegistreTransaction
from mesads.users.unittest import ClientTestCase as BaseClientTestCase

from ..factories import (
    ADSFactory,
    ADSManagerFactory,
    ADSManagerRequestFactory,
)


class ClientTestCase(BaseClientTestCase):
    def setUp(self):
        super().setUp()
        self.client, self.user = self.create_client()
        self.ads_manager = ADSManagerFactory()
        self.other_manager = ADSManagerFactory()
        self.ads_manager_request = ADSManagerRequestFactory(
            user=self.user, ads_manager=self.ads_manager
        )
        self.old_ads = ADSFactory(
            ads_manager=self.ads_manager, ads_creation_date=date(2013, 1, 1)
        )
        self.new_ads = ADSFactory(
            ads_manager=self.ads_manager, ads_creation_date=date(2016, 1, 1)
        )
        self.ads_other_manager = ADSFactory(
            ads_manager=self.other_manager, ads_creation_date=date(2013, 1, 1)
        )
        logging.disable(logging.CRITICAL)

    def tearDown(self):
        # Enable logging
        logging.disable(logging.NOTSET)


class TestListeRegistreTransactions(ClientTestCase):
    def test_get_list(self):
        EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )
        EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )
        EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )

        entree_autre = EntreeRegistreTransaction.objects.create(
            ads=self.ads_other_manager, statut=EntreeRegistreTransaction.ENREGISTREE
        )

        response = self.client.get(
            reverse("app.transaction-liste", kwargs={"manager_id": self.ads_manager.id})
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)

        self.assertQuerySetEqual(
            response.context["entrees"],
            EntreeRegistreTransaction.objects.filter(
                ads__ads_manager=self.ads_manager
            ).order_by("-date_transaction"),
        )
        self.assertTemplateUsed(
            response, "pages/ads_register/registre_transactions/transaction_liste.html"
        )
        self.assertNotIn(entree_autre, list(response.context["entrees"]))

    def test_get_list_only_draft(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )
        EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.BROUILLON
        )
        EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.BROUILLON_DOC
        )

        response = self.client.get(
            reverse(
                "app.transaction-liste",
                kwargs={"manager_id": self.ads_manager.id},
                query={"draft": "on"},
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)

        self.assertQuerySetEqual(
            response.context["entrees"],
            EntreeRegistreTransaction.objects.filter(
                ads__ads_manager=self.ads_manager,
                statut__in=[
                    EntreeRegistreTransaction.BROUILLON,
                    EntreeRegistreTransaction.BROUILLON_DOC,
                ],
            ).order_by("-date_transaction"),
        )
        self.assertNotIn(entree, list(response.context["entrees"]))


class TestArchiveRegistreTransactions(ClientTestCase):
    def test_get_list(self):
        EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            deleted_at=timezone.now(),
        )
        EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )

        entree_autre = EntreeRegistreTransaction.objects.create(
            ads=self.ads_other_manager,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            deleted_at=timezone.now(),
        )

        response = self.client.get(
            reverse(
                "app.transaction-liste-archives",
                kwargs={"manager_id": self.ads_manager.id},
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)

        self.assertQuerySetEqual(
            response.context["entrees"],
            EntreeRegistreTransaction.with_deleted.filter(
                ads__ads_manager=self.ads_manager, deleted_at__isnull=False
            ).order_by("-date_transaction"),
        )
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_liste_archives.html",
        )
        self.assertNotIn(entree_autre, list(response.context["entrees"]))


class TestRestaurationRegistreTransactions(ClientTestCase):
    def test_post_restauration(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            deleted_at=timezone.now(),
        )

        assert not EntreeRegistreTransaction.objects.filter(id=entree.id).exists()

        response = self.client.post(
            reverse(
                "app.transaction-restauration",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )
        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-liste-archives",
                kwargs={"manager_id": self.ads_manager.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        assert EntreeRegistreTransaction.objects.filter(id=entree.id).exists()

    def test_post_restauration_not_allowed(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.ads_other_manager,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            deleted_at=timezone.now(),
        )

        assert not EntreeRegistreTransaction.objects.filter(id=entree.id).exists()

        response = self.client.post(
            reverse(
                "app.transaction-restauration",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )

        assert response.status_code == http.HTTPStatus.NOT_FOUND
        assert not EntreeRegistreTransaction.objects.filter(id=entree.id).exists()


class TestArchivageRegistre(ClientTestCase):
    def test_get(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )

        response = self.client.get(
            reverse(
                "app.transaction-archivage",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )

        assert response.status_code == http.HTTPStatus.OK
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_archivage.html",
        )

    def test_get_already_archived(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            deleted_at=timezone.now(),
        )

        response = self.client.get(
            reverse(
                "app.transaction-archivage",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )

        assert response.status_code == http.HTTPStatus.NOT_FOUND

    def test_get_other_manager(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.ads_other_manager, statut=EntreeRegistreTransaction.ENREGISTREE
        )

        response = self.client.get(
            reverse(
                "app.transaction-archivage",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )

        assert response.status_code == http.HTTPStatus.NOT_FOUND

    def test_post(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.ENREGISTREE
        )

        response = self.client.post(
            reverse(
                "app.transaction-archivage",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )
        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-liste",
                kwargs={"manager_id": self.ads_manager.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        entree.refresh_from_db()
        assert entree.deleted_at is not None

    def test_post_other_manager(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.ads_other_manager, statut=EntreeRegistreTransaction.ENREGISTREE
        )

        response = self.client.post(
            reverse(
                "app.transaction-archivage",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )

        assert response.status_code == http.HTTPStatus.NOT_FOUND


class TestChangementStatutRegistre(ClientTestCase):
    def test_post_public(self):
        ads_manager = self.ads_manager
        assert not ads_manager.registre_transaction_public
        response = self.client.post(
            reverse("app.transaction-statut", kwargs={"manager_id": ads_manager.id}),
            data={"registre_transaction_public": 1},
        )
        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-liste",
                kwargs={"manager_id": self.ads_manager.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        ads_manager.refresh_from_db()
        assert ads_manager.registre_transaction_public

    def test_post_prive(self):
        ads_manager = self.ads_manager
        ads_manager.registre_transaction_public = True
        ads_manager.save()
        assert ads_manager.registre_transaction_public
        response = self.client.post(
            reverse("app.transaction-statut", kwargs={"manager_id": ads_manager.id}),
            data={"registre_transaction_public": 0},
        )
        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-liste",
                kwargs={"manager_id": self.ads_manager.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        ads_manager.refresh_from_db()
        assert not ads_manager.registre_transaction_public


class TestSelectionADS(ClientTestCase):
    def test_get_selection_ads(self):
        response = self.client.get(
            reverse(
                "app.transaction-choix-ads", kwargs={"manager_id": self.ads_manager.id}
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_selection_ads.html",
        )
        form = response.context["form"]
        self.assertIn(self.old_ads, list(form.fields["ads"].queryset))
        self.assertNotIn(self.new_ads, list(form.fields["ads"].queryset))
        self.assertNotIn(self.ads_other_manager, list(form.fields["ads"].queryset))

    def test_post_selection_ads_ok(self):
        response = self.client.post(
            reverse(
                "app.transaction-choix-ads", kwargs={"manager_id": self.ads_manager.id}
            ),
            data={"ads": self.old_ads.id},
        )

        self.assertEqual(EntreeRegistreTransaction.objects.count(), 1)
        entree = EntreeRegistreTransaction.objects.last()
        self.assertEqual(entree.ads, self.old_ads)
        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-documents",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )

    def test_post_selection_ads_not_ok(self):
        response = self.client.post(
            reverse(
                "app.transaction-choix-ads", kwargs={"manager_id": self.ads_manager.id}
            ),
            data={"ads": self.new_ads.id},
        )
        self.assertEqual(EntreeRegistreTransaction.objects.count(), 0)
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        self.assertEqual(
            response.context["form"].errors["ads"],
            [
                (
                    "Sélectionnez un choix valide. "
                    "Ce choix ne fait pas partie de ceux disponibles."
                )
            ],
        )


class TestSelectionDocument(ClientTestCase):
    def setUp(self):
        super().setUp()
        self.entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads, statut=EntreeRegistreTransaction.BROUILLON
        )

    def test_get_selection_document(self):
        response = self.client.get(
            reverse(
                "app.transaction-documents",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": self.entree.id},
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_documents.html",
        )

    def test_post_selection_document_draft_ok(self):
        entree = self.entree
        response = self.client.post(
            reverse(
                "app.transaction-documents",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            data={
                "demande_cession": "on",
                "justificatif_exploitation": "on",
                "justificatif_montant": "on",
                "kbis_ou_siren": "on",
                "autres_documents": "on",
                "autres_documents_description": "Autre document",
                "documents_complet": "false",
                "action": "draft",
            },
        )
        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-liste",
                kwargs={"manager_id": self.ads_manager.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        entree.refresh_from_db()
        assert entree.demande_cession
        assert entree.justificatif_exploitation
        assert entree.justificatif_montant
        assert entree.kbis_ou_siren
        assert entree.autres_documents
        assert entree.autres_documents_description == "Autre document"
        assert not entree.documents_complet

    def test_post_selection_document_validate_ok(self):
        entree = self.entree
        response = self.client.post(
            reverse(
                "app.transaction-documents",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            data={
                "demande_cession": "on",
                "justificatif_exploitation": "on",
                "justificatif_montant": "on",
                "kbis_ou_siren": "on",
                "autres_documents": "on",
                "autres_documents_description": "Autre document",
                "documents_complet": "true",
                "action": "validate",
            },
        )
        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-enregistrement",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        entree.refresh_from_db()
        assert entree.demande_cession
        assert entree.justificatif_exploitation
        assert entree.justificatif_montant
        assert entree.kbis_ou_siren
        assert entree.autres_documents
        assert entree.autres_documents_description == "Autre document"
        assert entree.documents_complet


class TestEnregistrement(ClientTestCase):
    def setUp(self):
        super().setUp()

        validate_siren_patcher = patch(
            "mesads.app.forms.validate_siren",
            return_value=None,
        )
        self.mock_validate_siren = validate_siren_patcher.start()
        self.addCleanup(validate_siren_patcher.stop)

        self.entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.BROUILLON,
            documents_complet=True,
        )

    def test_get_enregistrement(self):
        response = self.client.get(
            reverse(
                "app.transaction-enregistrement",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": self.entree.id},
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_enregistrement.html",
        )

    def test_post_enregistrement_draft_ok(self):
        entree = self.entree
        response = self.client.post(
            reverse(
                "app.transaction-enregistrement",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            data={
                "date_transaction": date.today(),
                "montant_transaction": 8000,
                "ancien_exploitant": "Jane taxi",
                "nouvel_exploitant": "John taxi",
                "siren_nouvel_exploitant": "123456789",
                "action": "draft",
            },
        )

        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-liste",
                kwargs={"manager_id": self.ads_manager.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        entree.refresh_from_db()
        assert entree.date_transaction == date.today()
        assert entree.montant_transaction == 8000
        assert entree.ancien_exploitant == "Jane taxi"
        assert entree.nouvel_exploitant == "John taxi"
        assert entree.siren_nouvel_exploitant == "123456789"

        self.mock_validate_siren.assert_called_once_with("123456789")

    def test_post_enregistrement_unknown_action(self):
        entree = self.entree
        response = self.client.post(
            reverse(
                "app.transaction-enregistrement",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            data={
                "date_transaction": date.today(),
                "montant_transaction": 8000,
                "ancien_exploitant": "Jane taxi",
                "nouvel_exploitant": "John taxi",
                "siren_nouvel_exploitant": "123456789",
                "action": "unknown",
            },
        )

        assert response.status_code == http.HTTPStatus.OK

    def test_post_enregistrement_validate_ok(self):
        entree = self.entree
        response = self.client.post(
            reverse(
                "app.transaction-enregistrement",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            data={
                "date_transaction": date.today(),
                "montant_transaction": 8000,
                "ancien_exploitant": "Jane taxi",
                "nouvel_exploitant": "John taxi",
                "siren_nouvel_exploitant": "123456789",
                "action": "validate",
            },
        )

        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-confirmation",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        entree.refresh_from_db()
        assert entree.date_transaction == date.today()
        assert entree.montant_transaction == 8000
        assert entree.ancien_exploitant == "Jane taxi"
        assert entree.nouvel_exploitant == "John taxi"
        assert entree.siren_nouvel_exploitant == "123456789"

        self.mock_validate_siren.assert_called_once_with("123456789")
        assert entree.statut == EntreeRegistreTransaction.ENREGISTREE


class TestConfirmation(ClientTestCase):
    def test_get_confirmation(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            documents_complet=True,
        )
        response = self.client.get(
            reverse(
                "app.transaction-confirmation",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_confirmation.html",
        )


class TestEdition(ClientTestCase):
    def setUp(self):
        super().setUp()

        validate_siren_patcher = patch(
            "mesads.app.forms.validate_siren",
            return_value=None,
        )
        self.mock_validate_siren = validate_siren_patcher.start()
        self.addCleanup(validate_siren_patcher.stop)

        self.entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            documents_complet=True,
        )

    def test_get_edition(self):
        response = self.client.get(
            reverse(
                "app.transaction-edition",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": self.entree.id},
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_edition.html",
        )

    def test_post_edition_ok(self):
        entree = self.entree
        response = self.client.post(
            reverse(
                "app.transaction-edition",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": self.entree.id},
            ),
            data={
                "ads": entree.ads.id,
                "date_transaction": date.today(),
                "montant_transaction": 8000,
                "ancien_exploitant": "Jane taxi",
                "nouvel_exploitant": "John taxi",
                "siren_nouvel_exploitant": "123456789",
                "action": "validate",
            },
        )

        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-liste",
                kwargs={"manager_id": self.ads_manager.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        entree.refresh_from_db()
        assert entree.date_transaction == date.today()
        assert entree.montant_transaction == 8000
        assert entree.ancien_exploitant == "Jane taxi"
        assert entree.nouvel_exploitant == "John taxi"
        assert entree.siren_nouvel_exploitant == "123456789"

        self.mock_validate_siren.assert_called_once_with("123456789")


class TestHistorique(ClientTestCase):
    def setUp(self):
        super().setUp()

        validate_siren_patcher = patch(
            "mesads.app.forms.validate_siren",
            return_value=None,
        )
        validate_siren_patcher.start()
        self.addCleanup(validate_siren_patcher.stop)

        self.entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            documents_complet=True,
        )

    def get_url(self, manager_id=None):
        return reverse(
            "app.transaction-historique",
            kwargs={
                "manager_id": manager_id or self.ads_manager.id,
                "entree_id": self.entree.id,
            },
        )

    def test_historique_vide(self):
        response = self.client.get(self.get_url())
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_historique.html",
        )
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_historique_empty.html",
        )

    def test_historique_apres_modification_et_archivage(self):
        response = self.client.post(
            reverse(
                "app.transaction-edition",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": self.entree.id},
            ),
            data={
                "ads": self.entree.ads.id,
                "date_transaction": date.today(),
                "montant_transaction": 8000,
                "ancien_exploitant": "Jane taxi",
                "nouvel_exploitant": "John taxi",
                "siren_nouvel_exploitant": "123456789",
                "action": "validate",
            },
        )
        self.assertEqual(response.status_code, http.HTTPStatus.FOUND)

        response = self.client.post(
            reverse(
                "app.transaction-archivage",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": self.entree.id},
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.FOUND)

        # L'historique d'une entrée archivée reste consultable
        response = self.client.get(self.get_url())
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        revisions = response.context["history"].get_revisions()
        self.assertEqual(len(revisions), 2)
        for revision, _ in revisions:
            self.assertEqual(revision.user, self.user)
        self.assertContains(response, "John taxi")
        self.assertContains(response, "Archivée")

    def test_mauvais_gestionnaire(self):
        ADSManagerRequestFactory(user=self.user, ads_manager=self.other_manager)
        response = self.client.get(self.get_url(self.other_manager.id))
        self.assertEqual(response.status_code, http.HTTPStatus.NOT_FOUND)


class TestCreation(ClientTestCase):
    def setUp(self):
        super().setUp()

        validate_siren_patcher = patch(
            "mesads.app.forms.validate_siren",
            return_value=None,
        )
        self.mock_validate_siren = validate_siren_patcher.start()
        self.addCleanup(validate_siren_patcher.stop)

    def test_get_creation(self):
        response = self.client.get(
            reverse(
                "app.transaction-creation",
                kwargs={"manager_id": self.ads_manager.id},
            )
        )
        self.assertEqual(response.status_code, http.HTTPStatus.OK)
        self.assertTemplateUsed(
            response,
            "pages/ads_register/registre_transactions/transaction_creation.html",
        )

    def test_post_creation_ok(self):
        response = self.client.post(
            reverse(
                "app.transaction-creation",
                kwargs={"manager_id": self.ads_manager.id},
            ),
            data={
                "ads": self.old_ads.id,
                "date_transaction": date.today(),
                "montant_transaction": 8000,
                "ancien_exploitant": "Jane taxi",
                "nouvel_exploitant": "John taxi",
                "siren_nouvel_exploitant": "123456789",
                "action": "validate",
            },
        )

        assert EntreeRegistreTransaction.objects.count() == 1
        entree = EntreeRegistreTransaction.objects.last()

        self.assertRedirects(
            response,
            expected_url=reverse(
                "app.transaction-confirmation",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            ),
            status_code=http.HTTPStatus.FOUND,
            target_status_code=http.HTTPStatus.OK,
            fetch_redirect_response=True,
        )
        assert entree.ads == self.old_ads
        assert entree.date_transaction == date.today()
        assert entree.montant_transaction == 8000
        assert entree.ancien_exploitant == "Jane taxi"
        assert entree.nouvel_exploitant == "John taxi"
        assert entree.siren_nouvel_exploitant == "123456789"

        self.mock_validate_siren.assert_called_once_with("123456789")


class TestRegistresTransactionsPublicsView(ClientTestCase):
    def test_get_registres_transactions_publics(self):
        self.ads_manager.registre_transaction_public = True
        self.ads_manager.save()
        response = self.client.get(reverse("app.registres-transactions"))

        assert response.status_code == http.HTTPStatus.OK
        self.assertTemplateUsed(
            "pages/ads_register/registre_transactions/registres_transactions_publics.html"
        )
        assert response.context["ads_managers"].count() == 0

    def test_get_registres_transactions_publics_search_by_departement(self):
        self.ads_manager.registre_transaction_public = True
        self.ads_manager.save()
        response = self.client.get(
            reverse(
                "app.registres-transactions",
                query={"departement": self.ads_manager.administrator.prefecture.id},
            )
        )
        assert response.status_code == http.HTTPStatus.OK
        self.assertTemplateUsed(
            "pages/ads_register/registre_transactions/registres_transactions_publics.html"
        )
        assert self.ads_manager in response.context["ads_managers"]

    def test_get_registres_transactions_publics_search_by_libelle(self):
        self.ads_manager.registre_transaction_public = True
        self.ads_manager.save()
        response = self.client.get(
            reverse(
                "app.registres-transactions",
                query={"commune": self.ads_manager.content_object.libelle},
            )
        )
        assert response.status_code == http.HTTPStatus.OK
        self.assertTemplateUsed(
            "pages/ads_register/registre_transactions/registres_transactions_publics.html"
        )
        assert self.ads_manager in response.context["ads_managers"]

    def test_get_registres_transactions_publics_search_by_libelle_not_public(self):
        self.ads_manager.registre_transaction_public = False
        self.ads_manager.save()
        response = self.client.get(
            reverse(
                "app.registres-transactions",
                query={"commune": self.ads_manager.content_object.libelle},
            )
        )
        assert response.status_code == http.HTTPStatus.OK
        self.assertTemplateUsed(
            "pages/ads_register/registre_transactions/registres_transactions_publics.html"
        )
        assert self.ads_manager not in response.context["ads_managers"]


class TestRegistreTransactionsPublicView(ClientTestCase):
    def test_get_registre_transactions_privee(self):
        self.ads_manager.registre_transaction_public = False
        self.ads_manager.save()
        response = self.client.get(
            reverse(
                "app.registre-transactions-public",
                kwargs={"manager_id": self.ads_manager.id},
            )
        )

        assert response.status_code == http.HTTPStatus.NOT_FOUND

    def test_get_registre_transactions_public(self):
        self.ads_manager.registre_transaction_public = True
        self.ads_manager.save()
        response = self.client.get(
            reverse(
                "app.registre-transactions-public",
                kwargs={"manager_id": self.ads_manager.id},
            )
        )

        assert response.status_code == http.HTTPStatus.OK
        self.assertTemplateUsed(
            "pages/ads_register/registre_transactions/registre_transactions_public.html"
        )


class TestArreteCession(ClientTestCase):
    def test_get_arrete(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            documents_complet=True,
        )
        response = self.client.get(
            reverse(
                "app.transaction-arrete",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )
        assert response.status_code == http.HTTPStatus.OK
        assert response["Content-Type"] == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )


class TestCourrierTypeCession(ClientTestCase):
    def test_get_courrier_type(self):
        entree = EntreeRegistreTransaction.objects.create(
            ads=self.old_ads,
            statut=EntreeRegistreTransaction.ENREGISTREE,
            documents_complet=True,
        )
        response = self.client.get(
            reverse(
                "app.transaction-courrier",
                kwargs={"manager_id": self.ads_manager.id, "entree_id": entree.id},
            )
        )
        assert response.status_code == http.HTTPStatus.OK
        assert response["Content-Type"] == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
