from django.conf import settings
from django.contrib import admin, messages
from django.contrib.staticfiles import finders
from django.core.exceptions import PermissionDenied
from django.core.mail import EmailMultiAlternatives
from django.db.models import F, Q
from django.db.models.functions import Collate
from django.http import Http404, HttpResponseRedirect
from django.template.loader import render_to_string

from mesads.app.models import ADSManagerAdministrator, DemandeGestionPrefecture
from mesads.app.services.permissions import (
    log_demande_acces_change,
    renouvelle_demande_acces,
)
from mesads.common.mail import envoi_email


class AdministratorSelectFilter(admin.SimpleListFilter):
    title = "Prefecture"
    parameter_name = "prefecture"

    def lookups(self, request, model_admin):
        return [
            (administrator.pk, administrator.prefecture)
            for administrator in ADSManagerAdministrator.objects.order_by(
                "prefecture__numero"
            )
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(administrator=self.value())
        return queryset


@admin.register(DemandeGestionPrefecture)
class DemandeGestionPrefectureAdmin(admin.ModelAdmin):
    autocomplete_fields = ["user"]
    list_display = (
        "user",
        "prefecture",
        "statut",
        "accepted_at",
        "expire_at",
        "created_at",
    )
    change_form_template = "admin/app/demande_gestion_prefecture/change_form.html"

    search_fields = ("user__email",)

    list_filter = ("statut", AdministratorSelectFilter)

    @admin.display(description="Préfecture")
    def prefecture(self, obj):
        return obj.administrator.prefecture

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        if request.method == "POST" and "_renouvellement" in request.POST:
            demande = self.get_object(request, object_id)
            if demande is None or not demande.renouvelable:
                raise Http404

            if not self.has_change_permission(request, demande):
                raise PermissionDenied

            self.renouvellement_demande(demande, request)

            self.message_user(
                request,
                "La demande a été renouvelée avec succès.",
                messages.SUCCESS,
            )

            return HttpResponseRedirect(request.path)
        return super().changeform_view(request, object_id, form_url, extra_context)

    def renouvellement_demande(self, demande, request):
        renouvelle_demande_acces(demande, actor=request.user, request=request)
        self.notification_renouvellement(demande, request)

    def notification_renouvellement(self, demande, request):
        envoi_email(
            content_template_txt="demande_gestion_prefecture/email_demande_gestion_prefecture_confirmation_renouvellement.txt",
            content_template_mjml="demande_gestion_prefecture/email_demande_gestion_prefecture_confirmation_renouvellement.mjml",
            context={
                "demande": demande,
                "email_contact": settings.MESADS_CONTACT_EMAIL,
            },
            destinataires=[demande.user.email],
            sujet="Mes ADS - Confirmation de renouvellement d'accès préfecture.",
        )

    def save_model(self, request, obj, form, change):
        accepted = False
        old_statut = None
        if obj.pk and change:
            old_obj = self.model.objects.get(pk=obj.pk)
            old_statut = old_obj.statut
            if (
                old_obj.statut != DemandeGestionPrefecture.ACCEPTE
                and obj.statut == DemandeGestionPrefecture.ACCEPTE
            ):
                obj.accepte(commit=False)
                accepted = True

        super().save_model(request, obj, form, change)

        log_demande_acces_change(
            obj, old_statut=old_statut, actor=request.user, request=request
        )

        if accepted:
            self.validation_demande(obj, request)

    def delete_model(self, request, obj):
        log_demande_acces_change(
            obj,
            old_statut=obj.statut,
            deleted=True,
            actor=request.user,
            request=request,
        )
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for obj in queryset.select_related("user", "administrator__prefecture"):
            log_demande_acces_change(
                obj,
                old_statut=obj.statut,
                deleted=True,
                actor=request.user,
                request=request,
            )
        super().delete_queryset(request, queryset)

    def validation_demande(self, obj, request):
        email_subject = render_to_string(
            "demande_gestion_prefecture/email_demande_gestion_prefecture_result_subject.txt",
            {
                "demande": obj,
            },
            request=request,
        ).strip()
        email_content = render_to_string(
            "demande_gestion_prefecture/email_demande_gestion_prefecture_result_content.txt",
            {
                "request": request,
                "demande": obj,
                "email_contact": settings.MESADS_CONTACT_EMAIL,
            },
            request=request,
        )
        email_content_html = render_to_string(
            "demande_gestion_prefecture/email_demande_gestion_prefecture_result_content.mjml",
            {
                "request": request,
                "demande": obj,
                "email_contact": settings.MESADS_CONTACT_EMAIL,
            },
            request=request,
        )

        email = EmailMultiAlternatives(
            subject=email_subject,
            body=email_content,
            from_email=settings.MESADS_CONTACT_EMAIL,
            to=[obj.user.email],
        )
        email.attach_alternative(email_content_html, "text/html")

        file_path = finders.find("Guide d'utilisation Préfectures.pdf")

        with open(file_path, "rb") as f:
            email.attach(
                "Guide d'utilisation Préfectures.pdf",
                f.read(),
                "application/pdf",
            )

        email.send(fail_silently=True)

    def get_search_results(self, request, queryset, search_term):
        """The field Users.email uses a non-deterministic collation, which makes
        it impossible to perform a LIKE query on it.

        By overriding this method, we can specify the collation to use for the search.
        """
        use_distinct = True
        queryset = queryset.annotate(collated_email=Collate(F("user__email"), "C"))
        queryset = queryset.filter(
            Q(
                collated_email__icontains=search_term,
            )
            | Q(administrator__prefecture__libelle=search_term)
        )
        return (
            queryset,
            use_distinct,
        )
