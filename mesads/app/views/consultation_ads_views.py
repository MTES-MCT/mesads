import re
from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.contrib.staticfiles import finders
from django.db.models import (
    BooleanField,
    Case,
    DateTimeField,
    ExpressionWrapper,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Now
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.views.generic import DetailView, ListView, View
from weasyprint import CSS, HTML

from mesads.app.forms import ConsultationADSForm
from mesads.app.models import (
    ADS,
    ADSUpdateLog,
    EntreeRegistreTransaction,
    InscriptionListeAttente,
)
from mesads.common.context_mixins import ADSManagerMixin
from mesads.fradm.models import EPCI, Aeroport, Commune, Prefecture
from mesads.users.models import ReadOnlyAccessAuditEntry

CRITERES_RECHERCHE = (
    "departement",
    "commune",
    "ads_aeroport",
    "immatriculation",
    "conducteur",
    "siret",
    "numero",
)


class ConsultationADSSearchView(ListView):
    template_name = "pages/ads_register/consultation_ads/consultation_ads_search.html"
    context_object_name = "results"
    paginate_by = 50

    def get_initial(self):
        departement = self.request.GET.get("departement")

        if not self.request.GET and self.request.user.prefecture_consultation:
            departement = self.request.user.prefecture_consultation.id

        return {
            "departement": departement,
            "commune": self.request.GET.get("commune", ""),
            "ads_aeroport": self.request.GET.get("ads_aeroport", False),
            "immatriculation": self.request.GET.get("immatriculation", ""),
            "conducteur": self.request.GET.get("conducteur", ""),
            "siret": self.request.GET.get("siret", ""),
            "numero": self.request.GET.get("numero", ""),
        }

    def get_queryset(self):
        filters = self.request.GET
        if not filters.get("departement") or not any(
            filters.get(field)
            for field in (
                "commune",
                "ads_aeroport",
                "immatriculation",
                "conducteur",
                "siret",
                "numero",
            )
        ):
            return ADS.objects.none()

        ReadOnlyAccessAuditEntry.objects.create(
            user=self.request.user,
            action=ReadOnlyAccessAuditEntry.Action.SEARCH,
            criteres={
                field: filters.get(field)
                for field in CRITERES_RECHERCHE
                if filters.get(field)
            },
        )

        qs = ADS.objects.all()
        departement = filters.get("departement")
        commune = filters.get("commune")
        ads_aeroport = filters.get("ads_aeroport")
        conducteur = filters.get("conducteur")

        simple_filters = {
            "immatriculation": "immatriculation_plate",
            "siret": "owner_siret",
            "numero": "number",
        }

        for param, field in simple_filters.items():
            if value := filters.get(param):
                qs = qs.filter(**{field: value})

        content_type_commune = ContentType.objects.get_for_model(Commune)
        content_type_prefecture = ContentType.objects.get_for_model(Prefecture)
        content_type_epci = ContentType.objects.get_for_model(EPCI)
        content_type_aeroport = ContentType.objects.get_for_model(Aeroport)

        if departement:
            qs = qs.filter(ads_manager__administrator__prefecture__id=departement)
        if commune:
            splitted_terms = re.findall(r"\w+", commune.strip())

            communes = Commune.objects
            prefectures = Prefecture.objects
            epcis = EPCI.objects
            aeroports = Aeroport.objects

            for term in splitted_terms:
                communes = communes.filter(libelle__unaccent__icontains=term)
                prefectures = prefectures.filter(libelle__unaccent__icontains=term)
                epcis = epcis.filter(name__unaccent__icontains=term)
                aeroports = aeroports.filter(name__unaccent__icontains=term)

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
                | Q(epci_commune__libelle__icontains=commune)
            )

        if ads_aeroport:
            qs = qs.filter(
                ads_manager__content_type__in=[
                    content_type_prefecture,
                    content_type_aeroport,
                ]
            )

        if conducteur:
            terms = re.findall(r"\w+", conducteur.strip())
            for term in terms:
                qs = qs.filter(
                    Q(owner_name__unaccent__icontains=term)
                    | Q(adsuser__name__unaccent__icontains=term)
                )

        latest_log_qs = ADSUpdateLog.objects.filter(ads=OuterRef("pk")).order_by(
            "-update_at"
        )
        qs = qs.annotate(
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
        return qs.order_by("ads_manager")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form"] = ConsultationADSForm(self.get_initial())
        return context


class ConsultationADSView(DetailView):
    template_name = "pages/ads_register/consultation_ads/consultation_ads.html"
    model = ADS
    pk_url_kwarg = "ads_id"

    def get_object(self, queryset=None):
        ads = super().get_object(queryset)
        ReadOnlyAccessAuditEntry.objects.create(
            user=self.request.user,
            action=ReadOnlyAccessAuditEntry.Action.VIEW,
            ads=ads,
        )
        return ads


class ConsultationADSPrefectureView(ADSManagerMixin, DetailView):
    template_name = (
        "pages/ads_register/consultation_ads/consultation_ads_prefecture.html"
    )
    model = ADS
    pk_url_kwarg = "ads_id"

    def get_queryset(self):
        return ADS.objects.filter(ads_manager=self.ads_manager)


class ConsultationInscriptionListeAttenteView(ADSManagerMixin, DetailView):
    template_name = (
        "pages/ads_register/consultation_ads/"
        "consultation_inscription_liste_attente.html"
    )
    model = InscriptionListeAttente
    pk_url_kwarg = "inscription_id"
    context_object_name = "inscription"

    def get_queryset(self):
        return InscriptionListeAttente.objects.filter(ads_manager=self.ads_manager)


class ConsultationEntreeRegistreTransactionView(ADSManagerMixin, DetailView):
    template_name = (
        "pages/ads_register/consultation_ads/"
        "consultation_entree_registre_transaction.html"
    )
    model = EntreeRegistreTransaction
    pk_url_kwarg = "entree_id"
    context_object_name = "entree"

    def get_queryset(self):
        return EntreeRegistreTransaction.objects.filter(
            ads__ads_manager=self.ads_manager
        ).select_related("ads")


class ExportADSPDFView(View):
    http_method_names = ["get"]

    def get(self, request, *args, **kwargs):
        ads = get_object_or_404(ADS, id=kwargs["ads_id"])
        ReadOnlyAccessAuditEntry.objects.create(
            user=request.user,
            action=ReadOnlyAccessAuditEntry.Action.EXPORT,
            ads=ads,
        )

        context = {"ads": ads}

        html_string = render_to_string(
            "pages/ads_register/consultation_ads/consultation_ads_export.html", context
        )
        filename = f"ads-{ads.number}.pdf"
        response = HttpResponse(
            content_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

        stylesheets = []
        dsfr_css_path = finders.find("@gouvfr/dsfr/dsfr.min.css")
        pdf_css_path = finders.find("css/pdf.css")
        if dsfr_css_path:
            stylesheets.append(CSS(filename=dsfr_css_path))

        if pdf_css_path:
            stylesheets.append(CSS(filename=pdf_css_path))

        HTML(string=html_string, base_url=request.build_absolute_uri()).write_pdf(
            target=response,
            stylesheets=stylesheets,
            pdf_variant="pdf/ua-1",
            metadata={
                "title": f"ADS {ads.number} - {ads.ads_manager.human_name}",
                "author": "MesADS",
                "language": "fr",
            },
        )

        return response
