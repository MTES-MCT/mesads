import csv

from django.contrib import admin
from django.db.models import F, Q
from django.db.models.functions import Collate
from django.http import HttpResponse
from reversion.admin import VersionAdmin

from ..models import ADSManagerAdministrator, ADSManagerRequest
from ..services.permissions import log_demande_acces_change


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
            return queryset.filter(ads_manager__administrator=self.value())
        return queryset


@admin.register(ADSManagerRequest)
class ADSManagerRequestAdmin(VersionAdmin):
    autocomplete_fields = ("ads_manager", "user")

    list_display = (
        "created_at",
        "user",
        "administration",
        "statut",
    )
    ordering = ("-created_at",)
    list_filter = (
        "statut",
        "user__is_active",
        AdministratorSelectFilter,
    )
    search_fields = ("user__email",)

    actions = ["download_as_csv"]

    readonly_fields = (
        "created_at",
        "accepted_at",
        "last_renew",
        "notified",
        "demande_renouvellement",
        "siret_proconnect",
        "verification_siret",
        "verification_siret_details",
    )

    def save_model(self, request, obj, form, change):
        old_statut = ADSManagerRequest.objects.get(pk=obj.pk).statut if change else None
        if obj.statut != old_statut:
            # Mêmes effets de bord que depuis l'espace préfecture : calcul de
            # la date d'expiration, remise à zéro des indicateurs de
            # renouvellement.
            # Dans l'absolu, on n'est pas censé gérer les demandes gestionnaires
            # depuis l'admin, c'est la responsabilité des prefectures
            if obj.statut == ADSManagerRequest.ACCEPTE:
                obj.accepte(commit=False)
            elif obj.statut == ADSManagerRequest.REFUSE:
                obj.refuse(commit=False)

        super().save_model(request, obj, form, change)
        log_demande_acces_change(
            obj, old_statut=old_statut, actor=request.user, request=request
        )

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
        for obj in queryset.select_related("user", "ads_manager"):
            log_demande_acces_change(
                obj,
                old_statut=obj.statut,
                deleted=True,
                actor=request.user,
                request=request,
            )
        super().delete_queryset(request, queryset)

    def download_as_csv(self, request, queryset):
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = "attachment; filename=demandes d'accès.csv"
        writer = csv.writer(response)
        writer.writerow(
            [
                "Date de la demande",
                "Email",
                "Identifiant du gestionnaire ADS",
                "Nom du gestionnaire",
                "Statut de la demande",
                "Date d'acceptation",
            ]
        )
        for obj in queryset:
            writer.writerow(
                [
                    obj.created_at,
                    obj.user.email,
                    obj.ads_manager.id,
                    obj.ads_manager.content_object.display_text(),
                    obj.get_statut_display(),
                    obj.accepted_at,
                ]
            )
        return response

    download_as_csv.short_description = "Télécharger la sélection au format CSV"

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
        )
        return (
            queryset,
            use_distinct,
        )

    @admin.display(description="Administration")
    def administration(self, ads_manager_request):
        return ads_manager_request.ads_manager.content_object.display_text()

    def get_queryset(self, request):
        req = super().get_queryset(request)
        req = req.prefetch_related("user")
        req = req.prefetch_related("ads_manager__content_type")
        req = req.prefetch_related("ads_manager__content_object")
        return req
