import csv
from datetime import date, timedelta

from django.contrib import admin, messages
from django.contrib.admin.options import IncorrectLookupParameters
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, F, Q
from django.db.models.functions import Collate
from django.http import HttpResponse, HttpResponseRedirect
from django.template.loader import render_to_string
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from reversion.models import Revision

from mesads.app.models import ADSManagerRequest, Notification
from mesads.common.admin_filters import DateRangeFilter
from mesads.vehicules_relais.models import Proprietaire

from .models import (
    NoteUtilisateur,
    PermissionAuditEntry,
    ReadOnlyAccessAuditEntry,
    User,
    UserAuditEntry,
)
from .services import log_permission_change


class ADSManagerRequestFilter(admin.SimpleListFilter):
    title = "Compte avec une demande pour gérer les ADS"

    parameter_name = "with_adsmanagerrequest"

    def lookups(self, request, model_admin):
        return (
            ("yes", "Oui"),
            ("no", "Non"),
        )

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(
                ads_manager_requests__isnull=False,
                ads_manager_requests__statut=ADSManagerRequest.ACCEPTE,
            )
        elif self.value() == "no":
            # Complémentaire du filtre "yes" : aucun accès gestionnaire accepté.
            return queryset.exclude(
                ads_manager_requests__statut=ADSManagerRequest.ACCEPTE,
            )


class ADSManagerAdministratorFilter(admin.SimpleListFilter):
    title = "Compte administrateur des gestionnaires"

    parameter_name = "with_adsmanagerrequestadmin"

    def lookups(self, request, model_admin):
        return (
            ("yes", "Oui"),
            ("no", "Non"),
        )

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(demandes_gestion_prefecture__statut="ACCEPTE")
        elif self.value() == "no":
            return queryset.exclude(demandes_gestion_prefecture__statut="ACCEPTE")


class ProprietaireFilter(admin.SimpleListFilter):
    title = "Compte propriétaire de taxis relais"

    parameter_name = "with_proprietaire"

    def lookups(self, request, model_admin):
        return (
            ("yes", "Oui"),
            ("no", "Non"),
        )

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(
                proprietaire__isnull=False, proprietaire__deleted_at__isnull=True
            )
        elif self.value() == "no":
            return queryset.filter(proprietaire__isnull=True)


class ProConnectFilter(admin.SimpleListFilter):
    title = "Compte rattaché à ProConnect"

    parameter_name = "with_proconnect"

    def lookups(self, request, model_admin):
        return (
            ("yes", "Oui"),
            ("no", "Non"),
        )

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(proconnect_sub__isnull=False)
        elif self.value() == "no":
            return queryset.filter(proconnect_sub__isnull=True)


class LastLoginFilter(admin.SimpleListFilter):
    title = "Date de la dernière connexion"

    parameter_name = "last_login_date"

    def lookups(self, request, model_admin):
        return (
            ("30", "Moins de 1 mois (30 jours)"),
            ("90", "Moins de 3 mois (90 jours)"),
            ("180", "Moins de 6 mois (180 jours)"),
            ("365", "Moins de 12 mois (365 jours)"),
            ("730", "Moins de 24 mois (730 jours)"),
        )

    def queryset(self, request, queryset):
        try:
            since = int(self.value())
        except TypeError:
            return queryset
        today = date.today()
        return queryset.filter(
            last_login__gte=today - timedelta(days=since),
        )


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    change_list_template = "admin/auth/user/change_list_with_export.html"

    list_display = (
        "date_joined",
        "email",
        "admin_roles",
        "last_login",
        "pro_connect",
        "is_active",
    )

    list_filter = (
        "is_active",
        ADSManagerRequestFilter,
        ADSManagerAdministratorFilter,
        ProprietaireFilter,
        ProConnectFilter,
        "proconnect_link_allowed",
        ("last_login", admin.EmptyFieldListFilter),
        LastLoginFilter,
    )

    actions = ("allow_proconnect_link",)

    fieldsets = []

    ordering = ("email",)

    fields = (
        "email",
        "password",
        "date_joined",
        "last_login",
        "is_superuser",
        "is_staff",
        "is_active",
        "proconnect_sub",
        "proconnect_siret",
        "proconnect_link_allowed",
        "admin_roles_link",
        "ads_manager_request_link",
        "notifications_link",
        "relais_links",
        "audit_entries_link",
        "permission_audit_entries_link",
    )

    readonly_fields = (
        "date_joined",
        "last_login",
        "admin_roles_link",
        "ads_manager_request_link",
        "notifications_link",
        # We don't want the flags is_staff and is_superuser to be changed by
        # mistake, so they are read-only. Only a technical administrator can
        # change them.
        "is_staff",
        "is_superuser",
        "relais_links",
        "audit_entries_link",
        "permission_audit_entries_link",
        "proconnect_sub",
        "proconnect_siret",
    )

    search_fields = ("email",)

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = super().get_readonly_fields(request, obj)
        # L'autorisation de rattachement par email n'a de sens que pour un
        # compte qui n'est pas encore rattaché à une identité ProConnect.
        if obj is None or obj.proconnect_sub:
            readonly_fields = (*readonly_fields, "proconnect_link_allowed")
        return readonly_fields

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "proconnect_link_allowed" in form.changed_data:
            log_permission_change(
                PermissionAuditEntry.Action.PROCONNECT_LINK_ALLOWED
                if obj.proconnect_link_allowed
                else PermissionAuditEntry.Action.PROCONNECT_LINK_REVOKED,
                obj,
                actor=request.user,
                request=request,
            )
        if change and "is_active" in form.changed_data:
            log_permission_change(
                PermissionAuditEntry.Action.USER_ACTIVATED
                if obj.is_active
                else PermissionAuditEntry.Action.USER_DEACTIVATED,
                obj,
                actor=request.user,
                request=request,
            )

    @admin.action(description="Autoriser le rattachement ProConnect par email")
    def allow_proconnect_link(self, request, queryset):
        # Même règle que dans le formulaire : l'autorisation n'a de sens que
        # pour un compte qui n'est pas encore rattaché à ProConnect.
        users = list(
            queryset.filter(proconnect_sub__isnull=True, proconnect_link_allowed=False)
        )
        for user in users:
            user.proconnect_link_allowed = True
            user.save(update_fields=["proconnect_link_allowed"])
            log_permission_change(
                PermissionAuditEntry.Action.PROCONNECT_LINK_ALLOWED,
                user,
                actor=request.user,
                request=request,
            )

        skipped = queryset.count() - len(users)
        self.message_user(
            request,
            f"{len(users)} compte(s) autorisé(s) au rattachement ProConnect.",
            messages.SUCCESS,
        )
        if skipped:
            self.message_user(
                request,
                f"{skipped} compte(s) ignoré(s) : déjà rattaché(s) à ProConnect "
                "ou déjà autorisé(s).",
                messages.WARNING,
            )

    def pro_connect(self, obj):
        return bool(obj.proconnect_sub)

    pro_connect.boolean = True
    pro_connect.short_description = "Pro Connect"

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "export-users/",
                self.admin_site.admin_view(self.export_user),
                name=f"{User._meta.app_label}_{User._meta.model_name}_export_user",
            ),
        ]
        return custom_urls + urls

    def export_user(self, request):
        """
        Vue qui renvoie le CSV des emails des Users correspondant aux filtres
        (et à la recherche) actuellement appliqués sur la liste des
        utilisateurs. Les paramètres de la liste sont transmis tels quels dans
        la query string.
        """
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        try:
            changelist = self.get_changelist_instance(request)
        except IncorrectLookupParameters:
            return HttpResponseRedirect(
                reverse(
                    f"admin:{User._meta.app_label}_{User._meta.model_name}_changelist"
                )
                + "?e=1"
            )

        emails = (
            changelist.get_queryset(request)
            .order_by("email")
            .values_list("email", flat=True)
            .distinct()
        )

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="users.csv"'
        writer = csv.writer(response)
        writer.writerow(["email"])
        for email in emails:
            if email:
                writer.writerow([email])
        return response

    def changelist_view(self, request, extra_context=None):
        """
        On passe au template l’URL du bouton d’export, avec les filtres
        actuellement appliqués sur la liste.
        """
        extra_context = extra_context or {}
        export_url = reverse(
            f"admin:{User._meta.app_label}_{User._meta.model_name}_export_user"
        )
        query_string = request.GET.urlencode()
        if query_string:
            export_url = f"{export_url}?{query_string}"
        extra_context["export_users_url"] = export_url
        return super().changelist_view(request, extra_context=extra_context)

    def get_search_results(self, request, queryset, search_term):
        """The field Users.email uses a non-deterministic collation, which makes
        it impossible to perform a LIKE query on it.

        By overriding this method, we can specify the collation to use for the search.
        """
        use_distinct = True
        queryset = queryset.annotate(collated_email=Collate(F("email"), "C"))
        queryset = queryset.filter(
            Q(
                collated_email__icontains=search_term,
            )
        )
        return (
            queryset,
            use_distinct,
        )

    def get_queryset(self, request):
        req = super().get_queryset(request)
        return req

    def admin_roles(self, user):
        roles = user.demandes_gestion_prefecture.filter(statut="ACCEPTE")
        return format_html("<br />".join(str(role.administrator) for role in roles))

    @admin.display(description="Compte administrateur des gestionnaires")
    def admin_roles_link(self, obj):
        ads_manager_request_link = (
            reverse("admin:app_demandegestionprefecture_changelist")
            + "?user="
            + str(obj.id)
        )
        return mark_safe(
            f'<a href="{ads_manager_request_link}">'
            f"Voir les  "
            "administrateurs des gestionnaires</a>"
        )

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Requêtes d'accès gestionnaire de cet utilisateur")
    def ads_manager_request_link(self, obj):
        ads_manager_request_link = (
            reverse("admin:app_adsmanagerrequest_changelist") + "?user=" + str(obj.id)
        )
        return mark_safe(
            f'<a href="{ads_manager_request_link}">'
            f"Voir les {obj.ads_manager_requests.count()} "
            "requêtes</a>"
        )

    @admin.display(
        description="Voir les notifications configurées pour cet utilisateur",
    )
    def notifications_link(self, obj):
        try:
            link = reverse(
                "admin:app_notification_change",
                kwargs={"object_id": obj.notification.id},
            )
            return mark_safe(
                f'<a href="{link}">Voir la configuration des notifications</a>'
            )
        except Notification.DoesNotExist:
            link = reverse(
                "admin:app_notification_add",
            )
            return mark_safe(f'<a href="{link}">Configurer les notifications</a>')

    def has_delete_permission(self, request, obj=None):
        """Forbid user deletion if the account is referenced by django
        reversion. To deactivate these users, we can simply set the flag
        is_active to False instead. This is to avoid removing users that are
        linked to important resources."""
        if obj:
            count = Revision.objects.filter(user=obj).count()
            if count:
                return False
        return True

    @admin.display(description="Registre des véhicules relais")
    def relais_links(self, obj):
        proprietaires = Proprietaire.objects.filter(users__in=[obj]).annotate(
            vehicules_count=Count("vehicule")
        )

        return render_to_string(
            template_name="admin/auth/user/table_proprietaire.html",
            context={"proprietaires": proprietaires},
        )

    @admin.display(description="Historique des connexions")
    def audit_entries_link(self, obj):
        url = (
            reverse("admin:users_userauditentry_changelist")
            + f"?user__id__exact={obj.id}"
        )
        return format_html('<a href="{}">Voir les connexions</a>', url)

    @admin.display(description="Historique des changements de permissions")
    def permission_audit_entries_link(self, obj):
        url = (
            reverse("admin:users_permissionauditentry_changelist")
            + f"?target_user__id__exact={obj.id}"
        )
        return format_html('<a href="{}">Voir les changements de permissions</a>', url)


@admin.register(UserAuditEntry)
class UserAuditEntryAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "action", "ip", "short_body")
    list_filter = ("action", ("created_at", DateRangeFilter))
    # user_email_det est une annotation ajoutée dans get_search_results.
    search_fields = ("ip", "body", "user_email_det")
    search_help_text = "Rechercher par IP, contenu ou email de l'utilisateur"
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

    def get_search_results(self, request, queryset, search_term):
        """The field User.email uses a non-deterministic collation, which makes
        it impossible to perform a LIKE query on it.

        By annotating the queryset with the email in a deterministic collation,
        the default admin search can be used on it alongside ip and body.
        """
        if search_term:
            queryset = queryset.annotate(user_email_det=Collate("user__email", "C"))
        return super().get_search_results(request, queryset, search_term)

    def short_body(self, obj):
        return obj.body[:75] + "..." if len(obj.body) > 75 else obj.body

    short_body.short_description = "Body"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PermissionAuditEntry)
class PermissionAuditEntryAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "target_user", "actor", "ip")
    list_filter = ("action", ("created_at", DateRangeFilter))
    list_select_related = ("target_user", "actor")
    date_hierarchy = "created_at"
    ordering = ("-created_at",)
    raw_id_fields = ("target_user", "actor")
    search_fields = ("target_user__email", "actor__email")
    search_help_text = "Rechercher par email de l'utilisateur concerné ou de l'auteur"

    def get_search_results(self, request, queryset, search_term):
        """The field User.email uses a non-deterministic collation, which makes
        it impossible to perform a LIKE query on it.

        By overriding this method, we can specify the collation to use for the search.
        """
        if search_term:
            queryset = queryset.annotate(
                target_user_email_det=Collate("target_user__email", "C"),
                actor_email_det=Collate("actor__email", "C"),
            ).filter(
                Q(target_user_email_det__icontains=search_term)
                | Q(actor_email_det__icontains=search_term)
            )
        return queryset, False

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReadOnlyAccessAuditEntry)
class ReadOnlyAccessAuditEntryAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "user", "ads", "criteres")
    list_filter = ("action", ("created_at", DateRangeFilter))
    list_select_related = ("user", "ads")
    date_hierarchy = "created_at"
    ordering = ("-created_at",)
    raw_id_fields = ("user", "ads")
    # user_email_det est une annotation ajoutée dans get_search_results.
    search_fields = ("user_email_det",)
    search_help_text = "Rechercher par email de l'utilisateur"

    def get_search_results(self, request, queryset, search_term):
        """The field User.email uses a non-deterministic collation, which makes
        it impossible to perform a LIKE query on it.
        """
        if search_term:
            queryset = queryset.annotate(user_email_det=Collate("user__email", "C"))
        return super().get_search_results(request, queryset, search_term)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class NoteFaciliteFilter(admin.SimpleListFilter):
    title = "Note facilité"
    parameter_name = "note_facilite"

    def lookups(self, request, model_admin):
        return (
            (1, "1"),
            (2, "2"),
            (3, "3"),
            (4, "4"),
            (5, "5"),
        )

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(note_facilite=self.value())
        return queryset


class NoteQualiteFilter(admin.SimpleListFilter):
    title = "Note qualité"
    parameter_name = "note_qualite"

    def lookups(self, request, model_admin):
        return (
            (1, "1"),
            (2, "2"),
            (3, "3"),
            (4, "4"),
            (5, "5"),
        )

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(note_qualite=self.value())
        return queryset


@admin.register(NoteUtilisateur)
class NoteUtilisateurAdmin(admin.ModelAdmin):
    @admin.display(description="Utilisateur")
    def utilisateur(self, note):
        return note.user.email

    def has_change_permission(self, request, obj=None):
        return False

    list_display = (
        "utilisateur",
        "note_qualite",
        "note_facilite",
    )

    search_fields = ("user__email",)

    list_filter = [
        NoteQualiteFilter,
        NoteFaciliteFilter,
    ]

    def get_queryset(self, request):
        qs = NoteUtilisateur.objects
        qs = qs.prefetch_related("user")
        qs = qs.filter(Q(note_facilite__isnull=False) | Q(note_qualite__isnull=False))
        return qs

    def get_search_results(self, request, queryset, search_term):
        """The field User.email uses a non-deterministic collation, which makes
        it impossible to perform a LIKE query on it.

        By overriding this method, we can specify the collation to use for the search.
        """
        qs = queryset
        if search_term:
            qs = qs.annotate(user_email_det=Collate("user__email", "C")).filter(
                user_email_det__icontains=search_term
            )
        return qs, False
