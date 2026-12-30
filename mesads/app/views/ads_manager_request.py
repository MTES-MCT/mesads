from django.conf import settings
from django.contrib import messages
from django.core.exceptions import SuspiciousOperation
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.html import format_html
from django.views.generic import View
from django.views.generic.edit import FormView

from mesads.common.mail import envoi_email

from ..forms import (
    ADSManagerForm,
)
from ..models import ADSManagerRequest, DemandeGestionPrefecture
from ..services.verification_siret import verifier_siret_demande


class DemandeGestionADSView(FormView):
    template_name = "pages/ads_register/demande_gestion_ads.html"
    form_class = ADSManagerForm

    def get_success_url(self):
        return reverse("app.ads-manager.administrations")

    def form_valid(self, form):
        ads_manager_request, created = ADSManagerRequest.objects.get_or_create(
            user=self.request.user,
            ads_manager=form.cleaned_data["ads_manager"],
            defaults={"siret_proconnect": self.request.user.proconnect_siret},
        )

        # Request already exists
        if not created:
            messages.warning(
                self.request,
                format_html(
                    self.get_message_for_existing_request(
                        ads_manager_request.ads_manager
                    )
                ),
            )
        # Send notifications to administrators.
        else:
            # Si l'API de l'INSEE ne répond pas, le cron
            # VerificationSiretADSManagerRequest réessaiera.
            verifier_siret_demande(ads_manager_request)

            messages.success(
                self.request,
                format_html(
                    self.get_message_for_new_request(ads_manager_request.ads_manager)
                ),
            )

            demandes_prefecture = DemandeGestionPrefecture.objects.filter(
                statut=DemandeGestionPrefecture.ACCEPTE,
                administrator=ads_manager_request.ads_manager.administrator,
            )

            emails = [
                demande.user.email
                for demande in demandes_prefecture
                if getattr(demande.user, "notification", None) is None
                or getattr(demande.user, "notification", None).ads_manager_requests
            ]

            envoi_email(
                content_template_txt="pages/email_ads_manager_request_administrator_content.txt",
                content_template_mjml="pages/email_ads_manager_request_administrator_content.mjml",
                context={
                    "request": self.request,
                    "ads_manager": form.cleaned_data["ads_manager"],
                    "user": self.request.user,
                },
                destinataires=emails,
                sujet_template="pages/email_ads_manager_request_administrator_subject.txt",
            )

        return super().form_valid(form)

    def get_message_for_existing_request(self, ads_manager):
        return """
            Vous avez déjà effectué une demande pour 
            gérer les ADS de %(administration)s. 
            Cette demande a été envoyée à %(prefecture)s qui devrait y 
            répondre rapidement.<br /><br />

            Si vous n'avez eu aucun retour depuis plusieurs jours, n'hésitez pas à 
            nous signaler le problème par email à 
            <a href="mailto:%(email)s">%(email)s</a>.
            <br /><br />
            Nous pourrons alors valider votre demande manuellement.
        """ % {
            "administration": ads_manager.content_object.display_fulltext(),
            "prefecture": ads_manager.administrator.prefecture.display_fulltext(),
            "email": settings.MESADS_CONTACT_EMAIL,
        }

    def get_message_for_new_request(self, ads_manager):
        return """
            Votre demande vient d'être envoyée à %(prefecture)s. 
            Vous recevrez une confirmation de validation de votre
            accès par mail.<br /><br />

            En cas de difficulté ou si vous n'obtenez pas de validation 
            de votre demande vous pouvez nous
            contacter par email à <a href="mailto:%(email)s">%(email)s</a>.<br /><br />

            Vous pouvez également demander un accès pour 
            la gestion des ADS d'une autre collectivité.
        """ % {
            "prefecture": ads_manager.administrator.prefecture.display_fulltext(),
            "email": settings.MESADS_CONTACT_EMAIL,
        }


class RenouvellementADSManagerRequest(View):
    def post(self, request, *args, **kwargs):
        ads_manager_request = get_object_or_404(
            ADSManagerRequest.objects.select_related("ads_manager__administrator"),
            user=request.user,
            ads_manager_id=self.kwargs["manager_id"],
            statut__in=[
                ADSManagerRequest.ACCEPTE,
                ADSManagerRequest.EXPIRE,
            ],
        )
        if not ads_manager_request.renouvelable:
            raise SuspiciousOperation("Demande non renouvelable")

        administrator = ads_manager_request.ads_manager.administrator
        demandes_prefecture = administrator.demandes_gestion_prefecture.filter(
            statut=DemandeGestionPrefecture.ACCEPTE
        ).select_related("user")
        emails = [demande.user.email for demande in demandes_prefecture]

        if emails:
            envoi_email(
                content_template_txt="pages/email_ads_manager_request_demande_renouvellement.txt",
                content_template_mjml="pages/email_ads_manager_request_demande_renouvellement.mjml",
                context={
                    "demande": ads_manager_request,
                    "base_url": settings.MESADS_BASE_URL,
                },
                destinataires=emails,
                sujet="Mes ADS - Demande de renouvellement d'accès gestionnaire.",
            )

        ads_manager_request.demande_renouvellement = True
        ads_manager_request.save(update_fields=["demande_renouvellement"])
        messages.success(
            self.request,
            "Votre demande de renouvellement a bien été transmise à votre préfecture",
        )
        return redirect("app.mes_acces")
