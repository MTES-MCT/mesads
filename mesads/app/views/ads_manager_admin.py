from collections import defaultdict
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib import messages
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import SuspiciousOperation
from django.db.models import (
    BooleanField,
    Case,
    Count,
    DateTimeField,
    ExpressionWrapper,
    F,
    FloatField,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Cast, Coalesce, Collate, Now, Round
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.safestring import mark_safe
from django.utils.text import slugify
from django.views.generic import CreateView, ListView, TemplateView, View
from reversion.models import Version

from mesads.app.forms import DemandeGestionPrefectureForm
from mesads.common.mail import envoi_email
from mesads.fradm.models import EPCI, Aeroport, Commune, Prefecture
from mesads.users.models import User

from ..models import (
    ADS,
    ADSManager,
    ADSManagerAdministrator,
    ADSManagerRequest,
    ADSUpdateLog,
    DemandeGestionPrefecture,
    EntreeRegistreTransaction,
    InscriptionListeAttente,
)
from ..services.export import (
    get_ads_data_for_excel_export,
    get_gestionnaires_data_for_excel_export,
)
from .export import ExcelExporter


class ADSManagerAdministratorMixin:
    ads_manager_administrator = None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["ads_manager_administrator"] = self.ads_manager_administrator
        return context

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.ads_manager_administrator = get_object_or_404(
            ADSManagerAdministrator, prefecture__id=self.kwargs.get("prefecture_id")
        )


class ADSManagerAdministratorListeGestionnaires(ADSManagerAdministratorMixin, ListView):
    template_name = "pages/ads_register/prefecture_liste_gestionnaires.html"
    model = ADSManager
    paginate_by = 50
    context_object_name = "ads_managers"
    ordering = ("content_type",)

    def get_queryset(self):
        latest_log_qs = ADSUpdateLog.objects.filter(ads=OuterRef("pk")).order_by(
            "-update_at"
        )

        # 2) Count how many ADS under this manager have latest_complete=True
        complete_updates_subquery_per_ads_manager = Subquery(
            ADS.objects.filter(ads_manager=OuterRef("id"))
            .annotate(
                latest_update_log=Subquery(latest_log_qs.values("update_at")[:1]),
                latest_update_log_is_complete=Subquery(
                    latest_log_qs.values("is_complete")[:1]
                ),
                latest_update_log_is_outdated=Case(
                    When(
                        latest_update_log__lt=ExpressionWrapper(
                            Now() - timedelta(days=ADSUpdateLog.OUTDATED_LOG_DAYS),
                            output_field=DateTimeField(),
                        ),
                        then=Value(True),
                    ),
                    default=Value(False),
                    output_field=BooleanField(),
                ),
            )
            .filter(
                latest_update_log_is_complete=True, latest_update_log_is_outdated=False
            )
            .values("ads_manager")
            .annotate(count=Count("pk"))
            .values("count")[:1],
            output_field=IntegerField(),
        )

        nb_ads_subq = Subquery(
            ADS.objects.filter(ads_manager=OuterRef("pk"))
            .values("ads_manager")
            .annotate(c=Count("pk"))
            .values("c")[:1],
            output_field=IntegerField(),
        )

        nb_requests_subq = Subquery(
            ADSManagerRequest.objects.filter(
                ads_manager=OuterRef("pk"),
                statut=ADSManagerRequest.ACCEPTE,
            )
            .values("ads_manager")
            .annotate(c=Count("pk"))
            .values("c")[:1],
            output_field=IntegerField(),
        )

        qs = (
            ADSManager.objects.filter(administrator=self.ads_manager_administrator)
            .annotate(
                nb_managers=Coalesce(
                    nb_requests_subq, Value(0), output_field=IntegerField()
                ),
                nb_ads=Coalesce(nb_ads_subq, Value(0), output_field=IntegerField()),
                complete_updates_count=Coalesce(
                    complete_updates_subquery_per_ads_manager,
                    Value(0),
                    output_field=IntegerField(),
                ),
                pourcentage_completion=Case(
                    When(
                        nb_ads__gt=0,
                        then=Round(
                            Cast(F("complete_updates_count"), FloatField())
                            * Value(100.0)
                            / Cast(F("nb_ads"), FloatField()),
                        ),
                    ),
                    default=Value(0),
                    output_field=IntegerField(),
                ),
            )
            .order_by("content_type")
            .distinct()
        )
        search = self.request.GET.get("search")

        if not search:
            return qs

        content_type_commune = ContentType.objects.get_for_model(Commune)
        content_type_prefecture = ContentType.objects.get_for_model(Prefecture)
        content_type_epci = ContentType.objects.get_for_model(EPCI)
        content_type_aeroport = ContentType.objects.get_for_model(Aeroport)

        communes_ids = Commune.objects.filter(libelle__icontains=search).values("pk")
        prefectures_ids = Prefecture.objects.filter(libelle__icontains=search).values(
            "pk"
        )
        epcis_ids = EPCI.objects.filter(name__icontains=search).values("pk")
        aeroport_ids = Aeroport.objects.filter(name__icontains=search).values("pk")

        qs = qs.filter(
            Q(content_type=content_type_commune, object_id__in=Subquery(communes_ids))
            | Q(
                content_type=content_type_prefecture,
                object_id__in=Subquery(prefectures_ids),
            )
            | Q(content_type=content_type_epci, object_id__in=Subquery(epcis_ids))
            | Q(
                content_type=content_type_aeroport, object_id__in=Subquery(aeroport_ids)
            )
        )
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # For each ADS, get its latest is_complete flag
        latest_log_qs = ADSUpdateLog.objects.filter(ads=OuterRef("pk")).order_by(
            "-update_at"
        )

        context["manager_ids"] = [
            request.ads_manager.id
            for request in ADSManagerRequest.objects.filter(user=self.request.user)
        ]

        nb_ads_completes_prefecture = (
            ADS.objects.filter(
                ads_manager__administrator=self.ads_manager_administrator,
            )
            .annotate(
                latest_update_log=Subquery(latest_log_qs.values("update_at")[:1]),
                latest_update_log_is_complete=Subquery(
                    latest_log_qs.values("is_complete")[:1]
                ),
                latest_update_log_is_outdated=Case(
                    When(
                        latest_update_log__lt=ExpressionWrapper(
                            Now() - timedelta(days=ADSUpdateLog.OUTDATED_LOG_DAYS),
                            output_field=DateTimeField(),
                        ),
                        then=Value(True),
                    ),
                    default=Value(False),
                    output_field=BooleanField(),
                ),
            )
            .filter(
                latest_update_log_is_complete=True, latest_update_log_is_outdated=False
            )
            .count()
        )

        nb_total_ads_prefecture = ADS.objects.filter(
            ads_manager__administrator=self.ads_manager_administrator
        ).count()

        context["total_ads_for_prefecture"] = nb_total_ads_prefecture

        context["pourcentage_completion_prefecture"] = (
            round(nb_ads_completes_prefecture / nb_total_ads_prefecture * 100, 1)
            if nb_total_ads_prefecture
            else 0
        )

        context["nb_administrations"] = ADSManager.objects.filter(
            administrator=self.ads_manager_administrator
        ).count()

        context["search"] = self.request.GET.get("search")

        return context

    def post(self, request, *args, **kwargs):
        ads_manager = get_object_or_404(
            ADSManager,
            id=request.POST.get("ads_manager_id"),
            administrator=self.ads_manager_administrator,
        )
        ADSManagerRequest.objects.create(
            user=self.request.user,
            ads_manager=ads_manager,
            statut=ADSManagerRequest.ACCEPTE,
            accepted_at=date.today(),
            expire_at=date.today() + relativedelta(years=2),
        )
        url_access = reverse(
            "app.ads-manager-admin.requests",
            kwargs={"prefecture_id": self.kwargs["prefecture_id"]},
        )
        messages.success(
            request,
            mark_safe(
                f"""
                    <span>
                    <p>Vous êtes bien devenu gestionnaire de cette administration.</p>
                    <p><a href="{url_access}">Gérer les accès</a></p>
                    </span>
                """
            ),
        )
        return self.get(request, *args, **kwargs)


class ADSManagerRequestsChangeView(ADSManagerAdministratorMixin, View):
    AUTORISER = "autoriser"
    REFUSER = "refuser"
    RENOUVELER = "renouveler"

    actions = [AUTORISER, REFUSER, RENOUVELER]

    def post(self, request, *args, **kwargs):
        action = self.kwargs.get("action")
        ads_manager_request = get_object_or_404(
            ADSManagerRequest,
            pk=self.kwargs.get("ads_manager_request_id"),
            ads_manager__administrator=self.ads_manager_administrator,
        )
        if action not in self.actions:
            raise SuspiciousOperation("Invalid action")

        if action == self.AUTORISER:
            if ads_manager_request.statut in [
                ADSManagerRequest.EN_ATTENTE,
                ADSManagerRequest.REFUSE,
            ]:
                ads_manager_request.statut = ADSManagerRequest.ACCEPTE
                ads_manager_request.accepted_at = date.today()
                ads_manager_request.expire_at = date.today() + relativedelta(years=2)
                ads_manager_request.save(
                    update_fields=[
                        "statut",
                        "accepted_at",
                        "expire_at",
                    ]
                )
                messages.success(
                    self.request,
                    "La demande a bien été acceptée.",
                )
                envoi_email(
                    content_template_txt="pages/email_ads_manager_request_result_content.txt",
                    content_template_mjml="pages/email_ads_manager_request_result_content.mjml",
                    context={
                        "request": request,
                        "ads_manager_request": ads_manager_request,
                    },
                    destinataires=[ads_manager_request.user.email],
                    sujet_template="pages/email_ads_manager_request_result_subject.txt",
                )
            else:
                raise SuspiciousOperation("Invalid action")

        if action == self.REFUSER:
            ads_manager_request.statut = ADSManagerRequest.REFUSE
            ads_manager_request.save(
                update_fields=[
                    "statut",
                ]
            )
            messages.success(
                self.request,
                "La demande a bien été refusée.",
            )
            envoi_email(
                content_template_txt="pages/email_ads_manager_request_result_content.txt",
                content_template_mjml="pages/email_ads_manager_request_result_content.mjml",
                context={
                    "request": request,
                    "ads_manager_request": ads_manager_request,
                },
                destinataires=[ads_manager_request.user.email],
                sujet_template="pages/email_ads_manager_request_result_subject.txt",
            )
        if action == self.RENOUVELER:
            if not (
                ads_manager_request.renouvelable
                and ads_manager_request.demande_renouvellement
            ):
                raise SuspiciousOperation("Invalid action")
            else:
                ads_manager_request.statut = ADSManagerRequest.ACCEPTE
                ads_manager_request.last_renew = date.today()
                ads_manager_request.expire_at = max(
                    date.today(), ads_manager_request.expire_at
                ) + relativedelta(years=2)
                ads_manager_request.notified = False
                ads_manager_request.demande_renouvellement = False
                ads_manager_request.save(
                    update_fields=[
                        "statut",
                        "last_renew",
                        "expire_at",
                        "notified",
                        "demande_renouvellement",
                    ]
                )
                messages.success(
                    self.request,
                    "La demande a bien été renouvelée.",
                )
                envoi_email(
                    content_template_txt="pages/email_ads_manager_request_confirmation_renouvellement.txt",
                    content_template_mjml="pages/email_ads_manager_request_confirmation_renouvellement.mjml",
                    context={
                        "demande": ads_manager_request,
                        "email_contact": settings.MESADS_CONTACT_EMAIL,
                    },
                    destinataires=[ads_manager_request.user.email],
                    sujet=(
                        "Mes ADS - Confirmation de renouvellement d'accès gestionnaire."
                    ),
                )
        return redirect(
            reverse(
                "app.ads-manager-admin.requests",
                kwargs={"prefecture_id": self.kwargs["prefecture_id"]},
            )
        )


class ADSManagerAdminRequestsView(ADSManagerAdministratorMixin, TemplateView):
    """This view is used by ADSManagerAdministrators to validate
    ADSManagerRequests and list changes made by ADSManagers."""

    template_name = "pages/ads_register/ads_manager_admin_requests.html"

    def get_context_data(self, **kwargs):
        """
        Populate context with the list of ADSManagerRequest current user can accept.
        """
        context = super().get_context_data(**kwargs)
        context["statuts"] = ADSManagerRequest.STATUTS

        qs = (
            ADSManagerRequest.objects.select_related(
                "ads_manager",
                "ads_manager__administrator",
                "user",
            )
            .prefetch_related(
                "ads_manager__content_type",
                "ads_manager__content_object",
            )
            .filter(ads_manager__administrator=self.ads_manager_administrator)
        )

        demande_id = self.request.GET.get("id", "").strip()
        if demande_id.isdigit():
            qs = qs.filter(pk=int(demande_id))
            context["selected_id"] = demande_id

        if self.request.GET.get("statut"):
            qs = qs.filter(statut=self.request.GET.get("statut"))
            context["selected_statut"] = self.request.GET.get("statut")

        if self.request.GET.get("search"):
            context["search"] = self.request.GET.get("search")
            content_type_commune = ContentType.objects.get_for_model(Commune)
            content_type_prefecture = ContentType.objects.get_for_model(Prefecture)
            content_type_epci = ContentType.objects.get_for_model(EPCI)
            content_type_aeroport = ContentType.objects.get_for_model(Aeroport)

            splitted_terms = self.request.GET.get("search").strip().split(" ")

            communes = Commune.objects
            prefectures = Prefecture.objects
            epcis = EPCI.objects
            aeroports = Aeroport.objects
            users = User.objects

            for term in splitted_terms:
                communes = communes.filter(libelle__unaccent__icontains=term)
                prefectures = prefectures.filter(libelle__unaccent__icontains=term)
                epcis = epcis.filter(name__unaccent__icontains=term)
                aeroports = aeroports.filter(name__unaccent__icontains=term)
                users = users.annotate(collated_email=Collate(F("email"), "C")).filter(
                    collated_email__icontains=term
                )

            qs = qs.filter(
                Q(
                    ads_manager__content_type=content_type_commune,
                    ads_manager__object_id__in=communes.values("pk"),
                )
                | Q(
                    ads_manager__content_type=content_type_prefecture,
                    ads_manager__object_id__in=prefectures.values("pk"),
                )
                | Q(
                    ads_manager__content_type=content_type_epci,
                    ads_manager__object_id__in=epcis.values("pk"),
                )
                | Q(
                    ads_manager__content_type=content_type_aeroport,
                    ads_manager__object_id__in=aeroports.values("pk"),
                )
                | Q(user__in=users)
            )

        context["ads_manager_requests"] = qs.order_by(
            "-created_at",
        )
        return context


class ADSManagerExportView(ExcelExporter, View):
    ads_manager = None

    def setup(self, request, *args, **kwargs):
        self.ads_manager = get_object_or_404(ADSManager, id=kwargs.get("manager_id"))
        return super().setup(request, *args, **kwargs)

    def get_filename(self):
        administration = self.ads_manager.content_object.display_text()
        return slugify(f"ADS {administration}") + ".xlsx"

    def get_file_title(self):
        return f"ADS - {self.ads_manager.content_object.display_text().capitalize()}"

    def generate(self, workbook):
        headers, ads = get_ads_data_for_excel_export(ads_manager=self.ads_manager)

        self.add_sheet(
            workbook,
            "ADS enregistrées",
            "TableauADS",
            headers,
            ads,
        )


class PrefectureExportView(ADSManagerAdministratorMixin, ExcelExporter, View):
    def get_filename(self):
        return f"ADS_prefecture_{self.ads_manager_administrator.prefecture.numero}.xlsx"

    def get_file_title(self):
        return (
            f"Informations des ADS et gestionnaires - "
            f"{self.ads_manager_administrator.prefecture.display_text().capitalize()}"
        )

    def generate(self, workbook):
        headers_ads, ads = get_ads_data_for_excel_export(
            ads_manager_administrator=self.ads_manager_administrator
        )

        self.add_sheet(
            workbook,
            "ADS enregistrées",
            "TableauADS",
            headers_ads,
            ads,
        )

        headers_managers, ads_managers = get_gestionnaires_data_for_excel_export(
            self.ads_manager_administrator
        )

        self.add_sheet(
            workbook,
            "Gestionnaires ADS",
            "TableauGestionnaires",
            headers_managers,
            ads_managers,
        )


def get_history_entries(model, objects):
    """Retourne, pour chaque objet, la liste de ses modifications enregistrées
    par django-reversion, de la plus récente à la plus ancienne.
    """
    history_entries = defaultdict(list)
    versions = (
        Version.objects.get_for_model(model)
        .filter(object_id__in=[str(obj.pk) for obj in objects])
        .select_related("revision__user")
        .order_by("-revision__date_created")
    )
    for version in versions:
        revision = version.revision
        history_entries[int(version.object_id)].append(
            {
                "user_id": revision.user_id,
                "user_email": revision.user.email if revision.user else None,
                "modification_date": revision.date_created,
            }
        )
    return history_entries


class BaseAdminUpdatesView(ADSManagerAdministratorMixin, TemplateView):
    """Liste les 100 derniers objets modifiés de la préfecture, avec pour chacun
    l'historique de ses modifications enregistré par django-reversion.

    Les sous-classes définissent `model`, `object_name` (clé de l'objet dans
    chaque élément de `updates`) et implémentent `get_queryset()` et
    `get_ads_manager()`.
    """

    model = None
    object_name = None
    limit = 100

    def get_queryset(self):
        raise NotImplementedError

    def get_ads_manager(self, obj):
        raise NotImplementedError

    def get_updates(self):
        objects = list(self.get_queryset()[: self.limit])
        history_entries = get_history_entries(self.model, objects)
        return [
            {
                self.object_name: obj,
                "ads_manager": self.get_ads_manager(obj),
                "history_entries": history_entries[obj.pk],
            }
            for obj in objects
        ]

    def get_context_data(self, *args, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["updates"] = self.get_updates()
        return ctx


class ADSManagerAdminUpdatesView(BaseAdminUpdatesView):
    template_name = "pages/ads_register/ads_manager_admin_updates.html"
    model = ADS
    object_name = "ads"

    def get_queryset(self):
        return (
            ADS.objects.filter(
                ads_manager__administrator=self.ads_manager_administrator
            )
            .select_related("ads_manager__content_type")
            .prefetch_related("ads_manager__content_object")
            .order_by("-last_update")
        )

    def get_ads_manager(self, obj):
        return obj.ads_manager


class ADSManagerAdminListeAttenteUpdatesView(BaseAdminUpdatesView):
    template_name = "pages/ads_register/ads_manager_admin_updates_liste_attente.html"
    model = InscriptionListeAttente
    object_name = "inscription"

    def get_queryset(self):
        # with_deleted : les inscriptions archivées font partie des modifications
        # à afficher.
        return (
            InscriptionListeAttente.with_deleted.filter(
                ads_manager__administrator=self.ads_manager_administrator
            )
            .select_related("ads_manager__content_type")
            .prefetch_related("ads_manager__content_object")
            .order_by("-derniere_maj")
        )

    def get_ads_manager(self, obj):
        return obj.ads_manager


class ADSManagerAdminRegistreTransactionsUpdatesView(BaseAdminUpdatesView):
    template_name = (
        "pages/ads_register/ads_manager_admin_updates_registre_transactions.html"
    )
    model = EntreeRegistreTransaction
    object_name = "entree"

    def get_queryset(self):
        # with_deleted : les entrées archivées font partie des modifications
        # à afficher.
        return (
            EntreeRegistreTransaction.with_deleted.filter(
                ads__ads_manager__administrator=self.ads_manager_administrator
            )
            .select_related("ads__ads_manager__content_type")
            .prefetch_related("ads__ads_manager__content_object")
            .order_by("-derniere_maj")
        )

    def get_ads_manager(self, obj):
        return obj.ads.ads_manager


class DemandeGestionPrefectureView(CreateView):
    form_class = DemandeGestionPrefectureForm
    model = DemandeGestionPrefecture
    template_name = "pages/ads_register/demande_gestion_prefecture.html"

    def get_success_url(self):
        return reverse("app.homepage")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs.update({"user": self.request.user})
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(
            self.request,
            "Votre demande a bien été transmise à notre équipe",
        )
        self.envoi_email_notification(self.object)
        return response

    def envoi_email_notification(self, demande):
        envoi_email(
            content_template_txt="demande_gestion_prefecture/email_demande_gestion_prefecture_content.txt",
            content_template_mjml="demande_gestion_prefecture/email_demande_gestion_prefecture_content.mjml",
            context={
                "request": self.request,
                "demande": demande,
            },
            destinataires=[settings.MESADS_CONTACT_EMAIL],
            sujet_template="demande_gestion_prefecture/email_demande_gestion_prefecture_subject.txt",
        )


class RenouvellementDemandeGestionPrefecture(ADSManagerAdministratorMixin, View):
    def post(self, request, *args, **kwargs):
        demande_gestion_prefecture = get_object_or_404(
            DemandeGestionPrefecture,
            user=request.user,
            administrator=self.ads_manager_administrator,
            statut__in=[
                DemandeGestionPrefecture.ACCEPTE,
                DemandeGestionPrefecture.EXPIRE,
            ],
        )
        if not demande_gestion_prefecture.renouvelable:
            raise SuspiciousOperation("Demande non renouvelable")
        envoi_email(
            content_template_txt="demande_gestion_prefecture/email_demande_gestion_prefecture_demande_renouvellement.txt",
            content_template_mjml="demande_gestion_prefecture/email_demande_gestion_prefecture_demande_renouvellement.mjml",
            context={
                "demande": demande_gestion_prefecture,
                "base_url": settings.MESADS_BASE_URL,
            },
            destinataires=[settings.MESADS_CONTACT_EMAIL],
            sujet="Mes ADS - Demande de renouvellement d'accès préfecture.",
        )
        demande_gestion_prefecture.demande_renouvellement = True
        demande_gestion_prefecture.save()
        messages.success(
            self.request,
            "Votre demande de renouvellement a bien été transmise à notre équipe",
        )
        return redirect("app.mes_acces")
