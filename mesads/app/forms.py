from datetime import date

from dal import autocomplete
from dateutil.relativedelta import relativedelta
from django import forms
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.urls import reverse
from django.utils import timezone

from mesads.app.services.liste_attente import set_next_date_fin_validite
from mesads.common.api_insee import validate_siren
from mesads.common.validators import validate_file_size, validate_file_type
from mesads.fradm.forms import FrenchAdministrationForm
from mesads.fradm.models import EPCI, Aeroport, Commune, Prefecture

from .fields import NullBooleanField
from .models import (
    ADS,
    ADSLegalFile,
    ADSManager,
    ADSManagerAdministrator,
    ADSUser,
    DemandeGestionPrefecture,
    EntreeRegistreTransaction,
    InscriptionListeAttente,
)
from .widgets import BooleanSelect


class ADSManagerForm(FrenchAdministrationForm):
    """Form to retrieve an ADSManager.

    The base class FrenchAdministrationForm displays three fields to select
    either an EPCI, a Commune or a Prefecture, and allows to select only one of
    them.

    This class sets the field ads_manager to the selected choice.
    """

    def clean(self):
        # super() method ensures only one field is set
        super().clean()

        obj = list(
            {
                k: v
                for k, v in (
                    ("epci", self.cleaned_data.get("epci")),
                    ("prefecture", self.cleaned_data.get("prefecture")),
                    ("commune", self.cleaned_data.get("commune")),
                )
                if v
            }.values()
        )[0]

        content_type = ContentType.objects.get_for_model(obj)
        manager = ADSManager.objects.get(content_type=content_type, object_id=obj.id)

        self.cleaned_data["ads_manager"] = manager

    is_ads_manager = forms.BooleanField(
        required=True,
        label=(
            "J'atteste être gestionnaire d'ADS au sein "
            "d'une administration (mairie, EPCI ou préfecture)"
        ),
        help_text=(
            "Ne remplissez pas ce formulaire si vous êtes chauffeur de taxi, "
            "ou si vous n'êtes pas employé par une administration."
        ),
    )


class ADSManagerEditForm(forms.ModelForm):
    class Meta:
        model = ADSManager
        fields = (
            "no_ads_declared",
            "epci_delegate",
        )

    def __init__(self, instance=None, *args, **kwargs):
        super().__init__(instance=instance, *args, **kwargs)
        if instance.content_type.model_class() in (EPCI, Prefecture, Aeroport):
            self.fields["epci_delegate"].disabled = True
        elif instance.content_type.model_class() == Commune:
            self.fields["epci_delegate"].queryset = EPCI.objects.filter(
                departement=instance.content_object.departement
            )

    epci_delegate = forms.ModelChoiceField(
        queryset=None,
        label=ADSManager.epci_delegate.field.verbose_name,
        help_text=ADSManager.epci_delegate.field.help_text,
        required=False,
    )


class ADSForm(forms.ModelForm):
    """Form to edit or create an instance of ADS. If :param epci: is set, the
    field epci_commune is initialized to render an autocomplete field.

    INSEE provides a list of all the communes insides EPCIs and we should
    ideally only autocomplete with these communes. However, since we haven't
    imported this list yet, we only limit to all the communes inside the same
    departement."""

    class Meta:
        model = ADS
        fields = (
            "epci_commune",
            "number",
            "ads_creation_date",
            "ads_in_use",
            "ads_renew_date",
            "attribution_date",
            "accepted_cpam",
            "immatriculation_plate",
            "vehicle_compatible_pmr",
            "eco_vehicle",
            "owner_name",
            "owner_siret",
            "owner_phone",
            "owner_mobile",
            "owner_email",
            "notes",
            # It is important to leave "deleted_at" in the fields, otherwise
            # django.db.models.constraints.CheckConstraint.validate() will silently skip
            # the evaluation of the constraints using this field.
            # In other words, if deleted_at is not in the fields, saving the
            # form will not trigger the correct error message in case the unique
            # constraint is violated.
            "deleted_at",
        )

    def __init__(self, epci=None, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if epci:
            self.fields["epci_commune"] = forms.ModelChoiceField(
                queryset=None,
                widget=autocomplete.ListSelect2(),
                label=ADS.epci_commune.field.verbose_name,
                help_text=ADS.epci_commune.field.help_text,
                required=False,
            )
            self.fields["epci_commune"].queryset = Commune.objects.filter(
                departement=epci.departement
            )
            self.fields["epci_commune"].widget.url = reverse(
                "fradm.autocomplete.commune", kwargs={"departement": epci.departement}
            )

    def save(self, check=True):
        """More or less a copy of super().save(), but forwards `check` to the
        instance's save method."""
        self.instance.save(check=check)
        self._save_m2m()
        return self.instance

    ads_in_use = NullBooleanField(
        widget=BooleanSelect(),
        label=ADS.ads_in_use.field.verbose_name,
        help_text=ADS.ads_in_use.field.help_text,
        required=True,
    )

    certify = forms.BooleanField(
        label=(
            "Je certifie que les informations enregistrées sont à jour "
            "et ne comportent pas d'erreur de saisie."
        ),
        required=True,
        error_messages={
            "required": "Vous devez cocher cette case pour valider le formulaire."
        },
    )


class AutoDeleteADSUserFormSet(BaseInlineFormSet):
    """By default, to remove an entry from a formset, you need to render a
    checkbox "DELETE" that needs to be checked to remove the entry.

    Here, we override the private method _should_delete_form to ask to remove
    the entry if all the fields are empty.
    """

    def _should_delete_form(self, form):
        # If the form is invalid, cleaned_data might be empty. We do not want to
        # remove it otherwise errors won't be displayed.
        if not form.is_valid():
            return super()._should_delete_form(form)
        for key in set(form.fields.keys()) - set(["ads", "id", "status", "DELETE"]):
            if form.cleaned_data.get(key):
                return super()._should_delete_form(form)
        return True


ADSUserFormSet = inlineformset_factory(
    ADS,
    ADSUser,
    # It is important to leave "deleted_at" in the fields, otherwise
    # django.db.models.constraints.CheckConstraint.validate() will silently skip
    # the evaluation of the constraints using this field.
    # Does it suck? Yes. Did I spend 2 days to figure it out? Also yes.
    fields=(
        "status",
        "name",
        "siret",
        "license_number",
        "date_location_gerance",
        "deleted_at",
    ),
    can_delete=True,
    extra=0,
    formset=AutoDeleteADSUserFormSet,
)


ADSLegalFileFormSet = inlineformset_factory(
    ADS,
    ADSLegalFile,
    fields=("file",),
    can_delete=True,
    extra=0,
)


class ADSManagerDecreeForm(forms.Form):
    file = forms.FileField(
        label="Fichier", validators=[validate_file_size, validate_file_type]
    )
    date_arrete = forms.DateField(
        label="Date de prise de l'arrêté",
        validators=[MaxValueValidator(limit_value=date.today)],
    )
    nombre_ads = forms.IntegerField(
        label="Nombre d'ADS autorisées par l'arrêté", min_value=0
    )


class SearchVehiculeForm(forms.Form):
    immatriculation = forms.CharField(required=False)


class InscriptionListeAttenteForm(forms.ModelForm):
    ERROR_DATE_RENOUVELLEMENT_EMPTY = (
        "L'inscription semble dater de plus d’un an. "
        "Vérifiez si un dépôt de demande de renouvellement a eu lieu "
        "au cours des 12 derniers mois."
    )
    ERROR_DATE_RENOUVELLEMENT = (
        "Le renouvellement ne peut être antérieur à la date de dépot de l'inscription."
    )
    ERROR_DATE_DEPOT_FUTURE = (
        "La date de dépôt de l'inscription ne peut pas être dans le futur."
    )
    ERROR_DATE_RENOUVELLEMENT_FUTURE = (
        "La date de renouvellement ne peut pas être dans le futur."
    )
    ERROR_DATE_RENOUVELLEMENT_EXPIRED = (
        "La date de renouvellement ne peut être "
        "après la date de fin de validité de la demande."
    )

    class Meta:
        model = InscriptionListeAttente
        fields = (
            "numero",
            "nom",
            "prenom",
            "numero_licence",
            "numero_telephone",
            "email",
            "adresse",
            "date_depot_inscription",
            "date_dernier_renouvellement",
            "commentaire",
        )

    def __init__(self, ads_manager, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ads_manager = ads_manager

    def clean_date_depot_inscription(self):
        date_depot_inscription = self.cleaned_data["date_depot_inscription"]

        if date_depot_inscription and date_depot_inscription > date.today():
            raise forms.ValidationError(self.ERROR_DATE_DEPOT_FUTURE)

        return date_depot_inscription

    def clean(self):
        cleaned_data = super().clean()

        today = timezone.localdate()
        date_dernier_renouvellement = cleaned_data.get("date_dernier_renouvellement")
        date_depot_inscription = cleaned_data.get("date_depot_inscription")

        if date_depot_inscription and date_depot_inscription < today - relativedelta(
            years=1
        ):
            if not date_dernier_renouvellement:
                self.add_error(
                    "date_dernier_renouvellement", self.ERROR_DATE_RENOUVELLEMENT_EMPTY
                )

        if date_dernier_renouvellement:
            if (
                self.instance.date_fin_validite
                and date_dernier_renouvellement >= self.instance.date_fin_validite
            ):
                self.add_error(
                    "date_dernier_renouvellement",
                    self.ERROR_DATE_RENOUVELLEMENT_EXPIRED,
                )

            if (
                date_depot_inscription
                and date_dernier_renouvellement <= date_depot_inscription
            ):
                self.add_error(
                    "date_dernier_renouvellement",
                    self.ERROR_DATE_RENOUVELLEMENT,
                )
            if date_dernier_renouvellement > today:
                self.add_error(
                    "date_dernier_renouvellement", self.ERROR_DATE_RENOUVELLEMENT_FUTURE
                )

        return cleaned_data

    def save(self, commit=True):
        obj: InscriptionListeAttente = super().save(commit=False)
        obj.ads_manager = self.ads_manager

        set_next_date_fin_validite(obj)

        # Auto-génération si pas de numéro
        if not obj.numero:
            base_numero = ""
            if self.ads_manager.content_type.model == "commune":
                base_numero = self.ads_manager.content_object.insee
            elif self.ads_manager.content_type.model == "epci":
                base_numero = self.ads_manager.content_object.departement
            elif self.ads_manager.content_type.model == "prefecture":
                base_numero = self.ads_manager.content_object.numero

            count = InscriptionListeAttente.objects.filter(
                date_depot_inscription=obj.date_depot_inscription,
                ads_manager=self.ads_manager,
            ).count()
            obj.numero = (
                f"{base_numero}{obj.date_depot_inscription.strftime('%d%m%Y')}"
                f"{count + 1:04d}"
            )
        if commit:
            obj.save()

        return obj


class ArchivageInscriptionListeAttenteForm(forms.ModelForm):
    ERROR_COMMENTAIRE_AUTRE = (
        'Ce champ est obligatoire si vous choisissez le motif "Autre"'
    )

    class Meta:
        model = InscriptionListeAttente
        fields = ("nom", "prenom", "numero_licence", "motif_archivage", "commentaire")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["motif_archivage"].required = True
        self.fields["motif_archivage"].error_messages = {
            "required": "Merci de renseigner le motif d’archivage."
        }

    def clean(self):
        cleaned_data = super().clean()

        motif = cleaned_data.get("motif_archivage")
        if motif == InscriptionListeAttente.AUTRE and not cleaned_data.get(
            "commentaire"
        ):
            self.add_error(
                "commentaire",
                self.ERROR_COMMENTAIRE_AUTRE,
            )

        return cleaned_data


class ContactInscriptionListeAttenteForm(forms.ModelForm):
    EMPTY_DATE_CONTACT = "Merci de renseigner la date de contact."
    EMPTY_DELAI_REPONSE = "Merci de renseigner le délai de réponse."

    class Meta:
        model = InscriptionListeAttente
        fields = ("date_contact", "delai_reponse")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date_contact"].required = True
        self.fields["date_contact"].error_messages = {
            "required": self.EMPTY_DATE_CONTACT
        }
        self.fields["delai_reponse"].required = True
        self.fields["delai_reponse"].error_messages = {
            "required": self.EMPTY_DELAI_REPONSE
        }

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.status = InscriptionListeAttente.ATTENTE_REPONSE
        if commit:
            obj.save()
        return obj


class UpdateDelaiInscriptionListeAttenteForm(forms.ModelForm):
    EMPTY_DELAI_REPONSE = "Merci de renseigner le délai de réponse."

    class Meta:
        model = InscriptionListeAttente
        fields = ("delai_reponse",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["delai_reponse"].required = True
        self.fields["delai_reponse"].error_messages = {
            "required": self.EMPTY_DELAI_REPONSE
        }


class AttributionADSForm(forms.Form):
    numero = forms.CharField(label="Numéro de l'ADS")
    date_attribution = forms.DateField(label="Date de signature de l'arrêté")

    arrete = forms.FileField(
        label="Fichier de l'arrêté", validators=[validate_file_size, validate_file_type]
    )

    def __init__(self, *args, **kwargs):
        self.ads_manager = kwargs.pop("ads_manager")
        super().__init__(*args, **kwargs)

    def clean_numero(self):
        numero = self.cleaned_data["numero"]

        if ADS.objects.filter(ads_manager=self.ads_manager, number=numero):
            raise ValidationError("Ce numéro est déjà utilisé par une autre ADS.")

        return numero


class AdministrationSearchForm(forms.Form):
    departement = forms.ModelChoiceField(
        queryset=Prefecture.objects.all(),
        label="Département",
        required=False,
    )

    commune = forms.CharField(label="Commune", required=False)

    def is_filled(self):
        return self.cleaned_data.get("departement") or self.cleaned_data.get("commune")


class AdministratorChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.prefecture}"


class DemandeGestionPrefectureForm(forms.ModelForm):
    user = None

    administrator = AdministratorChoiceField(
        queryset=ADSManagerAdministrator.objects.all().order_by("prefecture__numero"),
        label="Département",
        required=True,
    )

    class Meta:
        model = DemandeGestionPrefecture
        fields = ["administrator", "statut_user"]

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def save(self, commit=True):
        obj: DemandeGestionPrefecture = super().save(commit=False)
        obj.user = self.user
        if commit:
            obj.save()

        return obj


class ConsultationADSForm(forms.Form):
    departement = forms.ModelChoiceField(
        queryset=Prefecture.objects.all(),
        label="Département",
        required=False,
    )

    commune = forms.CharField(label="Commune", required=False)

    ads_aeroport = forms.BooleanField(
        label="Rechercher dans les ADS aéroports", required=False
    )

    immatriculation = forms.CharField(
        label="Immatriculation du véhicule", required=False
    )
    conducteur = forms.CharField(label="Conducteur", required=False)
    siret = forms.CharField(label="SIRET", required=False)
    numero = forms.CharField(label="Numéro de l'ADS", required=False)


class ADSImportForm(forms.Form):
    file = forms.FileField(label="Fichier à importer")


class ADSChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        label = f"ADS-{obj.number}"
        if obj.owner_name:
            label = f"{label} -- {obj.owner_name}"
        if obj.owner_siret:
            label = f"{label} -- {obj.owner_siret}"
        return label


class ADSFormMixin:
    ads = ADSChoiceField(
        queryset=ADS.objects.none(),
        label="ADS",
        required=True,
    )

    def __init__(self, *args, ads_manager=None, **kwargs):
        super().__init__(*args, **kwargs)

        if ads_manager:
            self.fields["ads"].queryset = ADS.objects.filter(
                ads_manager=ads_manager, ads_creation_date__lt=settings.OLD_ADS_DATE
            )


class SirenValidationFormMixin:
    def clean_siren_nouvel_exploitant(self):
        siren = self.cleaned_data.get("siren_nouvel_exploitant")

        if siren:
            validate_siren(siren)

        return siren


class TransactionADSForm(ADSFormMixin, forms.ModelForm):
    class Meta:
        model = EntreeRegistreTransaction
        fields = ["ads"]

    ads = ADSChoiceField(
        queryset=ADS.objects.none(),
        label="ADS",
        required=True,
    )


COMPLETION_STATUTS = {
    "1": "Complet",
    "0": "Incomplet",
}


class TransactionDocumentsForm(forms.ModelForm):
    documents_complet = forms.TypedChoiceField(
        label="Indiquez l'état du dossier en fonction des pièces sélectionnées.",
        choices=[
            ("true", "Complet"),
            ("false", "Incomplet"),
        ],
        coerce=lambda value: value == "true",
        widget=forms.RadioSelect,
        required=True,
    )

    class Meta:
        model = EntreeRegistreTransaction
        fields = [
            "demande_cession",
            "justificatif_exploitation",
            "justificatif_montant",
            "kbis_ou_siren",
            "autres_documents",
            "autres_documents_description",
            "documents_complet",
        ]


class TransactionEnregistrementForm(SirenValidationFormMixin, forms.ModelForm):
    class Meta:
        model = EntreeRegistreTransaction
        fields = [
            "date_transaction",
            "montant_transaction",
            "ancien_exploitant",
            "nouvel_exploitant",
            "siren_nouvel_exploitant",
        ]
        labels = {
            "ancien_exploitant": "Nom - Prénom ou Dénomination sociale",
            "nouvel_exploitant": "Nom - Prénom ou Dénomination sociale",
        }


class TransactionUpdateForm(ADSFormMixin, SirenValidationFormMixin, forms.ModelForm):
    class Meta:
        model = EntreeRegistreTransaction
        fields = [
            "ads",
            "date_transaction",
            "montant_transaction",
            "ancien_exploitant",
            "nouvel_exploitant",
            "siren_nouvel_exploitant",
        ]
        labels = {
            "ancien_exploitant": "Nom - Prénom ou Dénomination sociale",
            "nouvel_exploitant": "Nom - Prénom ou Dénomination sociale",
        }

    ads = ADSChoiceField(
        queryset=ADS.objects.none(),
        label="ADS",
        required=True,
    )

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.statut = EntreeRegistreTransaction.ENREGISTREE
        if commit:
            instance.save()
        return instance
