import itertools
import json
import logging
import os
import re
from datetime import date, datetime

import requests
import reversion
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core import serializers
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.utils.html import mark_safe
from django_cleanup import cleanup

from mesads.common.mixins import (
    CharFieldsStripperMixin,
    SmartValidationMixin,
    SoftDeleteMixin,
)
from mesads.common.validators import validate_file_size, validate_file_type
from mesads.fradm.models import EPCI, Aeroport, Commune, Prefecture


def validate_no_ads_declared(ads_manager, value):
    if ads_manager.ads_set.count() > 0 and value:
        raise ValidationError(
            (
                "Impossible de déclarer que le gestionnaire ne gère "
                "aucune ADS, puisque des ADS sont déjà déclarées."
            )
        )
    if ads_manager.no_ads_declared and ads_manager.epci_delegate:
        raise ValidationError(
            (
                "Impossible de déclarer que le gestionnaire ne gère "
                "aucune ADS en même temps qu'un EPCI gestionnaire des ADS."
            )
        )


class ADSManager(SmartValidationMixin, models.Model):
    """Authority who can register a new ADS. Either a Prefecture, a Commune or
    a EPCI.
    """

    SMART_VALIDATION_WATCHED_FIELDS = {
        "no_ads_declared": validate_no_ads_declared,
        "epci_delegate": validate_no_ads_declared,
    }

    administrator = models.ForeignKey(
        "ADSManagerAdministrator", on_delete=models.RESTRICT, null=False
    )

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        limit_choices_to=models.Q(app_label="fradm", model="commune")
        | models.Q(
            app_label="fradm",
            model="epci",
        )
        | models.Q(
            app_label="fradm",
            model="prefecture",
        )
        | models.Q(app_label="fradm", model="aeroport"),
    )
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")

    no_ads_declared = models.BooleanField(
        null=False,
        default=False,
        verbose_name="L'administration ne gère aucune ADS",
        help_text="Cochez cette case si le gestionnaire ne gère aucune ADS.",
    )

    epci_delegate = models.ForeignKey(
        EPCI,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        verbose_name="EPCI gestionnaire des ADS",
        help_text=(
            "Si la gestion des ADS de votre administration est "
            "déléguée à un EPCI, sélectionnez-le ici."
        ),
    )

    is_locked = models.BooleanField(
        default=False,
        help_text=(
            "Cochez cette case pour empêcher la gestion "
            "manuelle des ADS pour cette administration"
        ),
    )

    liste_attente_publique = models.BooleanField(
        default=False,
        help_text=(
            "Cochez cette case pour que la liste "
            "d'attente de l'administration soit publique."
        ),
    )
    registre_transaction_public = models.BooleanField(
        default=False,
        help_text=(
            "Cochez cette case pour que le registre des "
            "transactions de l'administration soit publique."
        ),
    )

    class Meta:
        verbose_name = "Gestionnaire ADS"
        verbose_name_plural = "Gestionnaires ADS"
        unique_together = (("content_type", "object_id"),)

        # This is required, otherwise reverse relationship don't get the
        # attribute ads_count set by ADSManagerModelManager.
        base_manager_name = "objects"

    def __str__(self):
        return f"{self.content_type.name} - {self.content_object}"

    def human_name(self):
        if issubclass(self.content_type.model_class(), EPCI):
            return (
                f"EPCI — {self.content_object.name} ({self.content_object.departement})"
            )
        elif issubclass(self.content_type.model_class(), Prefecture):
            return (
                f"Préfecture — {self.content_object.libelle} "
                f"({self.content_object.numero})"
            )
        elif issubclass(self.content_type.model_class(), Commune):
            return (
                f"Commune — {self.content_object.libelle} ({self.content_object.insee})"
            )
        elif issubclass(self.content_type.model_class(), Aeroport):
            return (
                f"Aéroport — {self.content_object.name} "
                f"else({self.content_object.departement})"
            )
        # Never reached
        return str(self)  # pragma: nocover


def get_decree_filename(instance, filename):
    now = datetime.now().strftime("%Y-%m-%d_%H:%M:%S")
    filename = os.path.basename(filename)
    name = "/".join(
        [
            "ads_managers_decrees",
            "%s - %s"
            % (
                instance.ads_manager.id,
                instance.ads_manager.content_object.display_text(),
            ),
            f"{now} - {filename}",
        ]
    )
    return name


@cleanup.ignore
class ADSManagerDecree(models.Model):
    """
    Represents the decree that limits the number
    of ADS that can be created for administration.
    """

    creation_date = models.DateTimeField(
        auto_now_add=True, null=False, verbose_name="Date de création du fichier"
    )

    ads_manager = models.ForeignKey(
        ADSManager, on_delete=models.CASCADE, null=False, blank=False
    )

    date_arrete = models.DateField(verbose_name="Date de prise de l'arrêté")
    nombre_ads = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="Nombre d'ADS autorisées"
    )

    file = models.FileField(
        upload_to=get_decree_filename,
        null=False,
        blank=False,
        validators=[validate_file_size, validate_file_type],
    )

    def __str__(self):
        return f"Decree for ADSManager {self.ads_manager.id}"

    def human_filename(self):
        """Reverse of get_legal_filename."""
        basename = os.path.basename(self.file.name)
        return " ".join(basename.split("-")[3:])[1:]

    def exists_in_storage(self):
        """Returns False if file has been removed from storage, either manually
        or after a database restore."""
        return self.file.storage.exists(self.file.name)

    # Shim pour ne pas casser les migrations existantes
    @staticmethod
    def get_filename(instance, filename):
        return get_decree_filename(instance, filename)


class ADSManagerAdministrator(models.Model):
    """Administrator with the ability to manage users of ADSManager.

    :param users: Users who can manage the list of ads_managers.

    :param ads_managers: ADSManager managed by this administrator.

    :param expected_ads_count: Number of ADSManager expected for this prefecture.
    """

    referent_emails = models.TextField(
        null=False,
        blank=True,
        help_text=(
            "Emails des référents de votre préfecture, "
            "à contacter pour les questions relative aux ADS."
        ),
    )

    prefecture = models.OneToOneField(
        Prefecture, on_delete=models.CASCADE, null=False, blank=False
    )
    expected_ads_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Nombre de gestionnaires ADS attendus pour cette préfecture.",
    )

    notify_verification_enabled = models.BooleanField(
        default=False,
        blank=True,
        verbose_name="Activer les notifications pour la vérification",
        help_text=(
            "Si cette case est cochée, un mail sera envoyé mensuellement aux "
            "gestionnaires attachés à cette préfecture pour les notifier si au "
            "moins une de leur ADS n'est pas complète et à jour"
        ),
    )

    class Meta:
        verbose_name = "Administrateur des gestionnaires ADS"
        verbose_name_plural = "Administrateurs des gestionnaires ADS"

    def __str__(self):
        return f"Administrateur des gestionnaires de la préfecture {self.prefecture}"


class DemandeAcces(models.Model):
    EN_ATTENTE = "EN_ATTENTE"
    ACCEPTE = "ACCEPTE"
    REFUSE = "REFUSE"
    EXPIRE = "EXPIRE"

    STATUTS = [
        (EN_ATTENTE, "En attente"),
        (ACCEPTE, "Acceptée"),
        (REFUSE, "Refusée"),
        (EXPIRE, "Expirée"),
    ]
    statut = models.CharField(
        choices=STATUTS,
        default=EN_ATTENTE,
        blank=True,
        verbose_name="Statut de la demande",
    )

    accepted_at = models.DateField(
        null=True, blank=True, verbose_name="Date initiale d'acceptation"
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        null=False,
        verbose_name="Date initiale de création de la demande",
    )
    expire_at = models.DateField(
        null=True, blank=True, default=None, verbose_name="Date d'expiration"
    )
    last_renew = models.DateField(
        null=True,
        blank=True,
        default=None,
        verbose_name="Date du dernier renouvellement",
    )
    notified = models.BooleanField(
        default=False,
        verbose_name=(
            "Utilisateur notifié de l'expiration prochaine de ses droits d'accès"
        ),
    )
    demande_renouvellement = models.BooleanField(
        default=False,
        verbose_name="L'utilisateur a envoyé une demande de renouvellement",
    )

    class Meta:
        abstract = True

    def accepte(self, commit=True):
        self.statut = self.ACCEPTE
        self.accepted_at = date.today()
        self.expire_at = self.accepted_at + relativedelta(years=2)
        self.last_renew = None
        self.notified = False
        self.demande_renouvellement = False
        if not commit:
            return
        self.save(
            update_fields=[
                "statut",
                "accepted_at",
                "expire_at",
                "last_renew",
                "notified",
                "demande_renouvellement",
            ]
        )

    def refuse(self, commit=True):
        self.statut = self.REFUSE
        self.accepted_at = None
        self.expire_at = None
        self.last_renew = None
        self.notified = False
        self.demande_renouvellement = False
        if not commit:
            return
        self.save(
            update_fields=[
                "statut",
                "accepted_at",
                "expire_at",
                "last_renew",
                "notified",
                "demande_renouvellement",
            ]
        )

    def renouvelle(self):
        self.statut = self.ACCEPTE
        self.last_renew = date.today()
        self.expire_at = max(self.last_renew, self.expire_at) + relativedelta(years=2)
        self.notified = False
        self.demande_renouvellement = False
        self.save(
            update_fields=[
                "statut",
                "expire_at",
                "last_renew",
                "notified",
                "demande_renouvellement",
            ]
        )

    @property
    def renouvelable(self):
        if self.statut not in [self.ACCEPTE, self.EXPIRE]:
            return False
        if self.statut == self.EXPIRE:
            return True
        today = date.today()
        if self.expire_at and today <= self.expire_at < today + relativedelta(months=1):
            return True
        return False

    @property
    def is_expired(self):
        return self.statut == self.EXPIRE

    @property
    def is_accepted(self):
        return self.statut == self.ACCEPTE


@reversion.register
class ADSManagerRequest(DemandeAcces):
    """User request to become ADSManager. Has to be accepted by the
    administrator (ie. the prefecture) of the ADSManager.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=False,
        blank=False,
        related_name="ads_manager_requests",
    )
    ads_manager = models.ForeignKey(
        ADSManager,
        on_delete=models.CASCADE,
        null=False,
        blank=False,
        related_name="ads_manager_requests",
    )

    class Meta:
        unique_together = (("user", "ads_manager"),)
        verbose_name = "Demande pour devenir gestionnaire ADS"
        verbose_name_plural = "Demandes pour devenir gestionnaire ADS"

    def __str__(self):
        return f"Requete de {self.user} pour être administrateur de {self.ads_manager}"


@reversion.register
class DemandeGestionPrefecture(DemandeAcces):
    """Requête utilisateur pour devenir gestionnaire d'une préfecture.
    Elle doit être accepté par un membre de l'équipe de MesADS.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        blank=False,
        related_name="demandes_gestion_prefecture",
    )
    administrator = models.ForeignKey(
        ADSManagerAdministrator,
        on_delete=models.CASCADE,
        blank=False,
        related_name="demandes_gestion_prefecture",
    )

    statut_user = models.CharField(
        verbose_name="Statut au sein de la préfecture", max_length=255, default=""
    )

    class Meta:
        unique_together = (("user", "administrator"),)
        verbose_name = "Demande pour devenir gestionnaire de préfecture"
        verbose_name_plural = "Demandes pour devenir gestionnaire de préfecture"

    def __str__(self):
        return f"Requete de {self.user} pour être gestionnaire de {self.administrator}"


@reversion.register
class DemandeAccesLectureSeule(DemandeAcces):
    """Requête utilisateur pour pouvoir consulter les ADS d'une prefecture.
    Elle doit être accepté par un membre de l'équipe de MesADS.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        blank=False,
        related_name="demandes_acces_lecture_seule",
    )
    administrator = models.ForeignKey(
        ADSManagerAdministrator,
        on_delete=models.CASCADE,
        blank=False,
        related_name="demandes_acces_lecture_seule",
    )

    class Meta:
        unique_together = (("user", "administrator"),)
        verbose_name = "Demande pour un accès en lecture seule"
        verbose_name_plural = "Demandes pour accès en lecture seule"

    def __str__(self):
        return f"Requete de {self.user} pour consulter les ads de {self.administrator}"


def validate_siret(value):
    if not value:
        return

    if not re.match(r"^\d{14}$", value):
        raise ValidationError("Un SIRET doit être composé de 14 numéros")

    if not settings.INSEE_TOKEN:
        return

    try:
        resp = requests.get(
            f"https://api.insee.fr/api-sirene/3.11/siret/{value}",
            headers={"X-INSEE-Api-Key-Integration": settings.INSEE_TOKEN},
            timeout=1,
        )

    # INSEE API did not answer fast enough, consider the number is valid
    except requests.exceptions.Timeout:
        logging.exception("Timeout while verifying SIRET validity. Skip validation.")
        return
    except requests.exceptions.RequestException:
        logging.exception(
            "Unknown error while verifying SIRET validity. Skip validation."
        )
        return

    # Ok
    if resp.status_code >= 200 and resp.status_code < 300:
        return

    if resp.status_code == 404:
        raise ValidationError(
            (
                "D'après les données de l'INSEE, ce SIRET est invalide. "
                "Si le n° SIRET est récent, il est possible que les données de "
                "l'INSEE ne soient pas encore à jour. Dans ce cas, laissez ce champ "
                "vide puis complétez le d'ici quelques jours."
            )
        )

    if resp.status_code == 429:
        logging.info(
            f"INSEE API rate limit reached, could not verify SIRET validity {value}"
        )
        return

    # SIRET is valid, but not diffusable
    #
    # "La loi permet aux personnes physiques de s'opposer à la diffusion de
    # leurs données: les siren et siret correspondants sont alors qualifiés de
    # «non-diffusibles»."
    try:
        resp_json = resp.json()
    except requests.exceptions.JSONDecodeError:
        pass
    else:
        if resp.status_code == 403 and "non diffusable" in resp_json.get(
            "header", {}
        ).get("message", ""):
            return

    # Unknown case, log it to sentry for future investigation
    logging.error(
        "Unknown return value from INSEE API while checking for SIRET validity",
        extra={
            "insee": value,
            "resp_status_code": resp.status_code,
            "resp": resp.text,
        },
    )


def validate_siren(siren: str) -> None:
    siren = siren.strip().replace(" ", "")

    if len(siren) != 9:
        raise ValidationError(
            "Le numéro SIREN doit contenir exactement 9 chiffres.",
        )

    if not siren.isdigit():
        raise ValidationError(
            "Le numéro SIREN ne doit contenir que des chiffres.",
        )

    try:
        response = requests.get(
            f"https://api.insee.fr/api-sirene/3.11/siren/{siren}",
            headers={"X-INSEE-Api-Key-Integration": settings.INSEE_TOKEN},
            timeout=5,
        )

    except requests.Timeout as exc:
        raise ValidationError(
            (
                "La vérification du numéro SIREN a expiré. "
                "Veuillez réessayer ultérieurement."
            ),
        ) from exc

    except requests.ConnectionError as exc:
        raise ValidationError(
            ("Impossible de contacter le service de vérification des numéros SIREN."),
        ) from exc

    except requests.RequestException as exc:
        raise ValidationError(
            "Une erreur est survenue lors de la vérification du numéro SIREN.",
        ) from exc

    if response.status_code == 404:
        raise ValidationError(
            "Ce numéro SIREN n'existe pas.",
        )

    if response.status_code in (401, 403):
        raise ValidationError(
            "Le service de vérification des numéros SIREN est mal configuré.",
        )

    if response.status_code == 429:
        raise ValidationError(
            (
                "Le service de vérification des numéros SIREN reçoit trop "
                "de demandes. Veuillez réessayer ultérieurement."
            ),
        )

    if response.status_code >= 500:
        raise ValidationError(
            "Le service de vérification des numéros SIREN est indisponible.",
        )

    if not response.ok:
        raise ValidationError(
            "Le numéro SIREN n'a pas pu être vérifié.",
        )


ADS_UNIQUE_ERROR_MESSAGE = (
    "Une ADS avec ce numéro existe déjà. "
    "Supprimez l'ADS existante, ou utilisez un autre numéro."
)


@reversion.register
class ADS(SmartValidationMixin, CharFieldsStripperMixin, SoftDeleteMixin, models.Model):
    """Autorisation De Stationnement created by ADSManager."""

    SMART_VALIDATION_WATCHED_FIELDS = {
        "owner_siret": lambda _, siret: validate_siret(siret),
    }

    number = models.CharField(
        max_length=255,
        null=False,
        blank=False,
        verbose_name="Numéro de l'ADS",
        help_text=(
            "Le numéro est librement fixé par chaque autorité compétente "
            "en fonction de son organisation interne."
        ),
    )
    ads_manager = models.ForeignKey(ADSManager, on_delete=models.CASCADE)
    epci_commune = models.ForeignKey(
        Commune,
        on_delete=models.RESTRICT,
        blank=True,
        null=True,
        verbose_name="Commune de l'EPCI concernée par l'ADS",
    )

    creation_date = models.DateTimeField(auto_now_add=True, null=False)
    last_update = models.DateTimeField(auto_now=True, null=False)

    ads_creation_date = models.DateField(
        blank=True,
        null=True,
        verbose_name="Date de création initiale de l'ADS",
        help_text=mark_safe(
            "Indiquer la date à laquelle l'ADS a été attribuée à un "
            "titulaire pour la première fois."
            "<br />"
            "Pour les « anciennes ADS » <strong>entrez la date de création initiale "
            "de l'ADS</strong>, et pas la date éventuelle de cession "
            "à un nouveau titulaire."
        ),
    )

    ads_in_use = models.BooleanField(
        blank=False, null=False, verbose_name="L'ADS est-elle actuellement exploitée ?"
    )

    ads_renew_date = models.DateField(
        blank=True,
        null=True,
        verbose_name="Date du dernier renouvellement de l'ADS",
        help_text=(
            "Les ADS créées depuis le 1er octobre 2014 sont "
            "valables 5 ans et doivent être renouvelées."
        ),
    )

    attribution_date = models.DateField(
        blank=True,
        null=True,
        verbose_name="Date d'attribution de l'ADS au titulaire actuel",
        help_text=(
            "Date à laquelle le titulaire (propriétaire) actuel a racheté l'ADS. "
            "Laissez ce champ vide si le titulaire n'a pas changé depuis "
            "la création de l'ADS."
        ),
    )

    accepted_cpam = models.BooleanField(
        blank=True, null=True, verbose_name="Véhicule conventionné CPAM ?"
    )

    immatriculation_plate = models.CharField(
        max_length=128, null=False, blank=True, verbose_name="Plaque d'immatriculation"
    )

    vehicle_compatible_pmr = models.BooleanField(
        blank=True,
        null=True,
        verbose_name="Véhicule compatible PMR ?",
        help_text=(
            "Vous pouvez retrouver cette information sur la mention « J.3 : "
            "handicap » de la carte grise du véhicule concerné par l'ADS."
        ),
    )

    eco_vehicle = models.BooleanField(
        blank=True,
        null=True,
        verbose_name="Véhicule électrique ou hybride ?",
        help_text=mark_safe(
            "Vous pouvez retrouver cette information sur la mention P.3 de la "
            "carte grise du véhicule concerné par l'ADS. L'ensemble des "
            "abréviations est disponible sur legifrance : <a "
            'href="https://www.legifrance.gouv.fr/loda/article_lc/LEGIARTI000044084721"'
            ' target="_blank">'
            "https://www.legifrance.gouv.fr/loda/article_lc/LEGIARTI000044084721"
            '<span class="fr-sr-only"> Nouvelle fenêtre</span></a> '
        ),
    )

    owner_name = models.CharField(
        max_length=1024,
        blank=True,
        null=False,
        verbose_name="Titulaire de l'ADS",
        help_text=(
            "Pour les nouvelles ADS, précisez le nom et le prénom "
            "du titulaire de l'ADS. "
            "Pour les anciennes ADS, précisez le nom et le prénom du titulaire "
            "de l'ADS s'il s'agit d'une personne physique, sinon indiquez la "
            "raison sociale de la personne morale."
        ),
    )

    owner_siret = models.CharField(
        max_length=128,
        blank=True,
        null=False,
        verbose_name="SIRET du titulaire de l'ADS",
        help_text=(
            "Nous validons ce numéro en consultant les données officielles de "
            "l'INSEE. Indiquez le numéro de SIRET (14 chiffres) sans espace. "
        ),
    )

    owner_phone = models.CharField(
        max_length=128,
        blank=True,
        null=False,
        verbose_name="Téléphone fixe du titulaire de l'ADS",
    )
    owner_mobile = models.CharField(
        max_length=128,
        blank=True,
        null=False,
        verbose_name="Téléphone mobile du titulaire de l'ADS",
    )
    owner_email = models.CharField(
        max_length=128,
        blank=True,
        null=False,
        verbose_name="Email du titulaire de l'ADS",
    )

    notes = models.TextField(
        blank=True,
        null=False,
        verbose_name="Notes sur l'ADS",
        help_text=(
            "Champ libre pour les informations complémentaires utiles "
            "(numéro d'enregistrement dans le registre des transactions, informations "
            "importantes concernant la délivrance ou la cession de l'ADS, etc…)"
        ),
    )

    class Meta:
        verbose_name = "ADS"
        verbose_name_plural = "ADS"

        constraints = [
            models.UniqueConstraint(
                fields=["number", "ads_manager_id"],
                condition=Q(deleted_at__isnull=True),
                name="unique_ads_number",
                violation_error_message=ADS_UNIQUE_ERROR_MESSAGE,
            ),
            models.CheckConstraint(
                condition=Q(ads_creation_date__isnull=True)
                | Q(attribution_date__isnull=True)
                | Q(ads_creation_date__lte=F("attribution_date")),
                name="ads_creation_date_before_attribution_date",
                violation_error_message=(
                    "La date de création de l'ADS doit "
                    "être antérieure à la date d'attribution."
                ),
            ),
            #
            # !!! Note !!! In SQL, comparing a date with NULL is always NULL so we need
            #
            # to check for NULL before comparing with a date.
            # That's why the constraints below always
            # check date__isnull before date__gte or date__lt.
            #
            # Check attribution date:
            # - For new ADS, attribution date should be null
            # - For old ADS, attribution date can be set or not
            # - For unknown creation date, we allow attribution date to be set or
            # not to avoid blocking the creation when we don't know the creation date
            models.CheckConstraint(
                condition=(
                    Q(
                        ads_creation_date__isnull=False,
                        ads_creation_date__gte=date(2014, 10, 1),
                        attribution_date__isnull=True,
                    )
                    | Q(
                        ads_creation_date__isnull=False,
                        ads_creation_date__lt=date(2014, 10, 1),
                    )
                    | Q(ads_creation_date__isnull=True)
                ),
                name="attribution_date_null_for_new_ads",
                violation_error_message=(
                    "La date d'attribution ne peut être renseignée "
                    "que pour les ADS créées avant le 1er octobre 2014."
                ),
            ),
            # Check renewal date nullable:
            # - For new ADS, renew date can be set or not
            # - For old ADS, renew date must always be empty
            # - For unknown creation date, we allow attribution date to be set
            # or not to avoid blocking the creation when we don't know the creation date
            models.CheckConstraint(
                condition=(
                    Q(
                        ads_creation_date__isnull=False,
                        ads_creation_date__gte=date(2014, 10, 1),
                    )
                    | Q(
                        ads_creation_date__isnull=False,
                        ads_creation_date__lt=date(2014, 10, 1),
                        ads_renew_date__isnull=True,
                    )
                    | Q(ads_creation_date__isnull=True, ads_renew_date__isnull=True)
                ),
                name="renew_date_null_for_old_ads",
                violation_error_message=(
                    "La date de renouvellement ne peut être renseignée que "
                    "pour les ADS créées après le 1er octobre 2014."
                ),
            ),
            # Check renewal date content: if set,
            # renewal date must be after the creation date
            models.CheckConstraint(
                condition=Q(ads_renew_date__isnull=True)
                | Q(ads_renew_date__gte=F("ads_creation_date")),
                name="renew_date_after_creation_date",
                violation_error_message=(
                    "La date de renouvellement de l'ADS doit "
                    "être postérieure à la date de création."
                ),
            ),
        ]

    def __str__(self):
        return f"ADS {self.id}"

    def save(self, check=True, *args, **kwargs):
        if check:
            self.run_checks()
        return super().save(*args, **kwargs)

    def run_checks(self):
        """Raise an exception if the ADS is not valid"""
        if self.ads_manager.is_locked:
            raise ValidationError(
                (
                    "Il n'est pas possible d'apporter des modifications "
                    "sur les ADS d'une administration verrouillée."
                )
            )
        if self.ads_creation_date and self.ads_creation_date >= date(2014, 10, 1):
            existing_users = ADSUser.objects.filter(ads_id=self.id)
            if existing_users.count() > 1:
                raise ValidationError(
                    (
                        "Un seul exploitant peut être déclaré pour une "
                        "ADS créée après le 1er octobre 2014."
                    )
                )
            if (
                existing_users.exists()
                and existing_users.first().status != "titulaire_exploitant"
            ):
                raise ValidationError(
                    (
                        "Le conducteur doit nécessairement être le titulaire de l'ADS "
                        "(personne physique) pour une ADS créée après "
                        "le 1er octobre 2014."
                    )
                )

    def delete(self, *args, **kwargs):
        if self.ads_manager.is_locked:
            raise ValidationError(
                (
                    "Il n'est pas possible de supprimer une ADS "
                    "d'une administration verrouillée."
                )
            )
        return super().delete(*args, **kwargs)

    def ads_type(self):
        if self.ads_creation_date:
            if self.ads_creation_date >= date(2014, 10, 1):
                return "Nouvelle ADS"
            return "Ancienne ADS"
        return ""


@reversion.register
class ADSUpdateLog(SoftDeleteMixin, models.Model):
    ads = models.ForeignKey(
        ADS, on_delete=models.CASCADE, related_name="ads_update_logs"
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=False,
        verbose_name="Utilisateur ayant effectué la mise à jour",
        related_name="ads_update_logs",
    )

    serialized = models.TextField(
        blank=True,
        null=False,
        verbose_name="Données relatives à l'ADS lors de la mise à jour",
    )

    update_at = models.DateTimeField(auto_now_add=True)

    # True if all the important fields are set
    is_complete = models.BooleanField(
        default=False,
        verbose_name="Complétude des informations",
    )

    # For debug purpose, contains a list of all the fields that
    # should be set to consider the ADS complete.
    debug_missing_fields = models.TextField(
        blank=True,
        null=False,
        verbose_name="Message d'erreur de complétude",
    )

    # Number of days after which the log is considered outdated and should be reviewed
    # by the user
    OUTDATED_LOG_DAYS = 365 * 2

    class Meta:
        verbose_name = "Mise à jour ADS"
        verbose_name_plural = "Mises à jour ADS"

    def __str__(self):
        return f"Mise à jour de l'ADS {self.ads.number}"

    @classmethod
    def create_for_ads(self, ads, user):
        ads_users = ads.adsuser_set.all()
        serialized = serializers.serialize(
            "json",
            itertools.chain(
                [ads],
                ads_users,
                ads.adslegalfile_set.all(),
            ),
        )

        debug_missing_fields = []

        if not ads.ads_creation_date:
            debug_missing_fields.append(ADS.ads_creation_date.field.verbose_name)
        if ads.ads_in_use:
            if not ads.owner_name:
                debug_missing_fields.append(ADS.owner_name.field.verbose_name)
            if not ads.owner_siret:
                debug_missing_fields.append(ADS.owner_siret.field.verbose_name)
            if not ads.immatriculation_plate:
                debug_missing_fields.append(
                    ADS.immatriculation_plate.field.verbose_name
                )
            """
            if ads.vehicle_compatible_pmr is None:
                debug_missing_fields.append(
                    ADS.vehicle_compatible_pmr.field.verbose_name
                )
            """
            if ads.eco_vehicle is None:
                debug_missing_fields.append(ADS.eco_vehicle.field.verbose_name)
            if len(ads_users) == 0:
                debug_missing_fields.append(
                    "Vous devez renseigner au moins un conducteur"
                )
            else:
                for idx, ads_user in enumerate(ads_users):
                    if not ads_user.license_number:
                        debug_missing_fields.append(
                            (
                                f"Conducteur {idx + 1}: "
                                f"{ADSUser.license_number.field.verbose_name}"
                            )
                        )
        return ADSUpdateLog.objects.create(
            ads=ads,
            user=user,
            serialized=serialized,
            is_complete=len(debug_missing_fields) == 0,
            debug_missing_fields=json.dumps(debug_missing_fields),
        )

    def get_missing_fields(self):
        return json.loads(self.debug_missing_fields)

    def is_outdated(self):
        return self.update_at < timezone.now() - timezone.timedelta(
            days=self.OUTDATED_LOG_DAYS
        )


def get_legal_filename(instance, filename):
    now = datetime.now().strftime("%Y-%m-%d_%H:%M:%S")
    filename = os.path.basename(filename)
    name = "/".join(
        [
            "%s %s - %s"
            % (
                instance.ads.ads_manager.content_type.name.capitalize(),
                instance.ads.ads_manager.content_object.id,
                instance.ads.ads_manager.content_object.display_text().capitalize(),
            ),
            f"{now}_ADS_{instance.ads.id}_{filename}",
        ]
    )
    return name


@cleanup.ignore
@reversion.register
class ADSLegalFile(
    SoftDeleteMixin,
    models.Model,
):
    ads = models.ForeignKey(ADS, on_delete=models.CASCADE)
    creation_date = models.DateField(auto_now_add=True, null=False)

    file = models.FileField(
        upload_to=get_legal_filename,
        blank=False,
        null=False,
        max_length=512,
        verbose_name="Fichier",
        validators=[validate_file_size, validate_file_type],
    )

    class Meta:
        verbose_name = "Arrêté portant sur l'attribution de l'ADS"
        verbose_name_plural = "Arrêtés portant sur l'attribution de l'ADS"

    def __str__(self):
        return f"Legal file {self.file.url} for ADS {self.ads.id}"

    def exists_in_storage(self):
        """Returns False if file has been removed from storage, either manually
        or after a database restore."""
        return self.file.storage.exists(self.file.name)

    def human_filename(self):
        """Reverse of get_legal_filename."""
        basename = os.path.basename(self.file.name)
        return re.split(r"ADS_[0-9]+_", basename)[-1]


@reversion.register
class ADSUser(
    SmartValidationMixin,
    CharFieldsStripperMixin,
    SoftDeleteMixin,
    models.Model,
):
    """ "Exploitant" of an ADS.

    For ADS created before Oct 01. 2014, the person exploiting the ADS could be
    distinct from the ADS owner.
    """

    ads = models.ForeignKey(ADS, on_delete=models.CASCADE)

    SMART_VALIDATION_WATCHED_FIELDS = {
        "siret": lambda _, siret: validate_siret(siret),
    }

    TITULAIRE_EXPLOITANT = "titulaire_exploitant"
    LEGAL_REPRESENTATIVE = "legal_representative"
    SALARIE = "salarie"
    COOPERATEUR = "cooperateur"
    LOCATAIRE_GERANT = "locataire_gerant"

    ADS_USER_STATUS = [
        (
            TITULAIRE_EXPLOITANT,
            "Le titulaire de l'ADS (personne physique)",
        ),
        (
            LEGAL_REPRESENTATIVE,
            (
                "Le représentant légal de la société titulaire "
                "de l'ADS (gérant ou président non salarié)"
            ),
        ),
        (
            SALARIE,
            "Salarié du titulaire de l'ADS",
        ),
        (
            COOPERATEUR,
            "Le locataire-coopérateur de l'ADS",
        ),
        (
            LOCATAIRE_GERANT,
            "Le locataire-gérant de l'ADS",
        ),
    ]

    status = models.CharField(
        max_length=255,
        choices=ADS_USER_STATUS,
        blank=True,
        null=False,
        verbose_name="Qui est le conducteur du taxi ?",
    )
    name = models.CharField(
        max_length=1024,
        blank=True,
        null=False,
        verbose_name="Nom du conducteur",
    )
    siret = models.CharField(
        max_length=128,
        blank=True,
        null=False,
        verbose_name="SIRET de l'exploitant de l'ADS",
        help_text=(
            "Nous validons ce numéro en consultant les données officielles de "
            "l'INSEE. Indiquez le numéro de SIRET (14 chiffres) sans espace. "
        ),
    )
    license_number = models.CharField(
        max_length=64,
        blank=True,
        null=False,
        verbose_name="Numéro de la carte professionnelle",
    )
    date_location_gerance = models.DateField(
        blank=True,
        null=True,
        verbose_name="Date du contrat de location-gérance",
    )

    class Meta:
        verbose_name = "Exploitant de l'ADS"
        verbose_name_plural = "Exploitants de l'ADS"
        constraints = [
            # there can be only one titulaire_exploitant for a given ADS
            models.UniqueConstraint(
                fields=("ads", "status"),
                condition=Q(status="titulaire_exploitant", deleted_at__isnull=True),
                name="only_one_titulaire_exploitant",
                violation_error_message=(
                    "Il ne peut y avoir qu'un seul titulaire par ADS."
                ),
            ),
            # name should be empty if status = 'titulaire_exploitant', because
            # the value is expected to be provided in ADS.owner_name
            models.CheckConstraint(
                condition=(
                    Q(
                        deleted_at__isnull=False,
                    )
                    | Q(
                        status="titulaire_exploitant",
                        name="",
                    )
                    | ~Q(
                        status="titulaire_exploitant",
                    )
                ),
                name="name_empty_for_titulaire_exploitant",
                violation_error_message=(
                    "Le nom du conducteur ne peut être renseigné "
                    "que s'il ne s'agit pas du titulaire de l'ADS."
                ),
            ),
            # SIRET should be empty if status = 'titulaire_exploitant', because the
            # value is expected to be provided in ADS.owner_siret
            models.CheckConstraint(
                condition=(
                    Q(
                        deleted_at__isnull=False,
                    )
                    | Q(
                        status="titulaire_exploitant",
                        siret="",
                    )
                    | ~Q(
                        status="titulaire_exploitant",
                    )
                ),
                name="siret_empty_for_titulaire_exploitant",
                violation_error_message=(
                    "Le SIRET du conducteur ne peut pas "
                    "être renseigné pour le titulaire de l'ADS."
                ),
            ),
            # SIRET should be empty if status = 'legal_representative', because
            # the value is expected to be provided in ADS.owner_siret
            models.CheckConstraint(
                condition=(
                    Q(
                        deleted_at__isnull=False,
                    )
                    | Q(
                        status="legal_representative",
                        siret="",
                    )
                    | ~Q(
                        status="legal_representative",
                    )
                ),
                name="siret_empty_for_legal_representative",
                violation_error_message=(
                    "Le SIRET du conducteur ne peut pas être "
                    "renseigné pour le représentant légal de la société."
                ),
            ),
            # SIRET should be empty if status = 'salarie',
            # because employees don't have a SIRET number
            models.CheckConstraint(
                condition=(
                    Q(
                        deleted_at__isnull=False,
                    )
                    | Q(
                        status="salarie",
                        siret="",
                    )
                    | ~Q(
                        status="salarie",
                    )
                ),
                name="siret_empty_for_salarie",
                violation_error_message=(
                    "Le SIRET du conducteur ne peut pas être renseigné pour un salarié."
                ),
            ),
            # date_location_gerance can only be set for locataire_gerant
            models.CheckConstraint(
                condition=Q(date_location_gerance__isnull=True)
                | Q(date_location_gerance__isnull=False, status="locataire_gerant"),
                name="ads_location_gerance_set_only_for_locataire_gerant",
                violation_error_message=(
                    "La date du contrat de location-gérance ne peut "
                    "être renseignée que pour un locataire-gérant."
                ),
            ),
        ]

    def __str__(self):
        return f"{self.name}"

    def save(self, *args, **kwargs):
        if (
            not self.deleted_at
            and self.ads.ads_creation_date
            and self.ads.ads_creation_date >= date(2014, 10, 1)
        ):
            existing_users = ADSUser.objects.filter(ads=self.ads).exclude(pk=self.pk)
            if existing_users.exists():
                raise ValidationError(
                    (
                        "Un seul exploitant peut être déclaré pour "
                        "une ADS créée après le 1er octobre 2014."
                    )
                )
            if self.status != self.TITULAIRE_EXPLOITANT:
                raise ValidationError(
                    (
                        "Le conducteur doit nécessairement être le titulaire de l'ADS "
                        "(personne physique) pour une ADS créée après "
                        "le 1er octobre 2014."
                    )
                )
        return super().save(*args, **kwargs)


def get_update_filename(instance, filename):
    now = datetime.now().strftime("%Y-%m-%d_%H:%M:%S")
    filename = os.path.basename(filename)
    name = "/".join(
        [
            "ADS_UPDATES",
            "%s - %s"
            % (
                instance.user.id,
                instance.user.email,
            ),
            f"{now} - {filename}",
        ]
    )
    return name


class ADSUpdateFile(models.Model):
    """The Préfecture de Police de Paris has a custom software to manage >20 000
    ADS. To send us updates, they upload a document on a weekly basis.
    """

    creation_date = models.DateTimeField(
        auto_now_add=True, null=False, verbose_name="Date de création du fichier"
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        null=False,
        blank=False,
        related_name="ads_update_files",
    )

    update_file = models.FileField(upload_to=get_update_filename, blank=False)

    imported = models.BooleanField(
        blank=False,
        null=False,
        default=False,
        verbose_name="Fichier importé dans notre base de données ?",
    )

    import_output = models.TextField(
        blank=True, null=False, verbose_name="Output du script d'import du fichier"
    )

    class Meta:
        verbose_name = "Fichier de mise à jour d'ADS"
        verbose_name_plural = "Fichiers de mise à jour d'ADS"

    def __str__(self):
        return (
            f"Update file from user {self.user.id} on "
            f"{self.creation_date}, imported={self.imported}"
        )

    # Shim pour ne pas casser les migrations existantes
    @staticmethod
    def get_update_filename(instance, filename):
        return get_update_filename(instance, filename)


class Notification(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        verbose_name="Utilisateur",
    )

    ads_manager_requests = models.BooleanField(
        default=True,
        null=False,
        verbose_name=(
            "Recevoir une notification lorsqu'une demande pour devenir "
            "gestionnaire ADS est créée (pour les préfectures uniquement)"
        ),
    )

    ads_created_or_updated = models.BooleanField(
        default=False,
        null=False,
        verbose_name=(
            "Recevoir une notification lorsqu'une ADS d'une administration gérée "
            "est créée ou modifiée (pour les préfectures uniquement)"
        ),
    )

    class Meta:
        verbose_name = "Notification"
        verbose_name_plural = "Notifications"

    def __str__(self):
        return f"Notifications pour l'utilisateur {self.user.email}"


WAITING_LIST_UNIQUE_ERROR_MESSAGE = (
    "Une entrée dans la liste d'attente avec ce numéro existe déjà."
)

WAITING_LIST_UNIQUE_LICENCE_ERROR_MESSAGE = (
    "Une inscription à une liste d'attente avec "
    "ce numéro de carte professionnelle existe déjà."
)


@reversion.register
class InscriptionListeAttente(CharFieldsStripperMixin, SoftDeleteMixin):
    UP_TO_DATE_DAYS = 90

    date_creation = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Date de création de l'inscription",
        help_text=(
            "Cette date est renseigné automatiquement "
            "lors de la création de l'inscription."
        ),
    )

    derniere_maj = models.DateTimeField(
        auto_now=True,
        verbose_name=(
            "Date de la dernière mise à jour de l'entrée de la liste d'attente"
        ),
        help_text=(
            "Cette date est mise à jour automatiquement à chaque fois "
            "que l'entrée de la liste d'attente est modifiée."
        ),
    )
    ads_manager = models.ForeignKey(
        ADSManager,
        on_delete=models.RESTRICT,
        related_name="inscriptions_liste_attente",
        verbose_name="Gestionnaire ADS",
    )

    numero = models.CharField(
        max_length=64,
        blank=True,
        verbose_name="Numéro d'enregistrement",
        help_text=(
            "Vous êtes libre de fixer le numéro de votre choix. "
            "Si vous ne remplissez pas ce champ, un numéro sera généré automatiquement."
        ),
    )

    nom = models.CharField(
        max_length=1024,
        verbose_name="Nom",
        help_text=(
            "Attention :  seule une personne physique peut être inscrite "
            "sur une liste d'attente, à l'exclusion des personnes morales (sociétés)"
        ),
    )

    prenom = models.CharField(
        max_length=1024,
        verbose_name="Prénom",
        help_text=(
            "Attention :  seule une personne physique peut être inscrite sur une "
            "liste d'attente, à l'exclusion des personnes morales (sociétés)"
        ),
    )

    numero_licence = models.CharField(
        max_length=64,
        verbose_name="N° de la carte professionnelle",
        help_text=(
            "Attention : il vous appartient de vérifier que le demandeur dispose "
            "d’une carte professionnelle en cours de validité au moment de "
            "l'inscription ou du renouvellement de la demande "
        ),
    )

    numero_telephone = models.CharField(
        max_length=128,
        blank=True,
        verbose_name="Téléphone",
    )

    email = models.EmailField(
        max_length=128,
        verbose_name="Adresse électronique",
        help_text="example@test.com",
    )

    adresse = models.CharField(
        max_length=4096,
        blank=True,
        verbose_name="Adresse postale",
    )

    date_depot_inscription = models.DateField(
        verbose_name="Date de dépôt de la demande initiale",
        help_text="Format: JJ/MM/AAAA",
    )

    date_dernier_renouvellement = models.DateField(
        verbose_name="Date de la dernière demande de renouvellement",
        blank=True,
        null=True,
        default=None,
        help_text="Format: JJ/MM/AAAA",
    )

    date_fin_validite = models.DateField(
        verbose_name="Date de fin de validité de la demande",
        help_text=(
            "Par défaut, la demande devient invalide si son "
            "dépôt initial ou son renouvellement date de plus d’un an."
        ),
        blank=True,
    )

    commentaire = models.TextField(
        blank=True,
        verbose_name="Commentaire",
        help_text=(
            "Champ libre pour les informations complémentaires utiles "
            "(date de la dernière relance, …)"
        ),
    )

    ABSENCE_REPONSE = "absence_reponse"
    INFORMATIONS_ERR = "informations_erronees"
    DEMANDE_NON_RENOUVELLEE = "demande_non_renouvellee"
    NON_RESPECT_CONDITIONS = "non_respect_conditions"
    DEMANDE_CANDIDAT = "demande_candidat"
    AUTRE = "autre"
    ADS_ATTRIBUEE = "ads_attribuee"

    MOTIFS_ARCHIVAGE = [
        (
            ABSENCE_REPONSE,
            "Absence de réponse du demandeur",
        ),
        (INFORMATIONS_ERR, "Informations erronnées"),
        (DEMANDE_NON_RENOUVELLEE, "Demande non renouvelée"),
        (NON_RESPECT_CONDITIONS, "Non respect des conditions réglementaires"),
        (DEMANDE_CANDIDAT, "A la demande du candidat"),
        (AUTRE, "Autre"),
        (ADS_ATTRIBUEE, "ADS attribuée"),
    ]

    motif_archivage = models.CharField(
        max_length=255,
        choices=MOTIFS_ARCHIVAGE,
        blank=True,
        verbose_name="Motif d'archivage",
    )

    INSCRIT = "inscrit"
    ATTENTE_REPONSE = "attente_reponse"
    REPONSE_OK = "reponse_ok"
    STATUTS = [
        (INSCRIT, "Inscrit"),
        (ATTENTE_REPONSE, "En attente de réponse du demandeur"),
        (REPONSE_OK, "Réponse positive du demandeur"),
    ]

    status = models.CharField(
        max_length=25,
        choices=STATUTS,
        blank=True,
        verbose_name="Statut de la demande",
        default=INSCRIT,
    )

    date_contact = models.DateField(
        verbose_name="Date de contact du demandeur",
        null=True,
        blank=True,
        help_text="Date à laquelle vous avez contacté le demandeur",
    )
    delai_reponse = models.PositiveIntegerField(
        verbose_name="Délai de réponse (en jours)",
        blank=True,
        null=True,
        help_text=(
            "Le délai de réponse que vous accordez "
            "au demandeur pour vous répondre (à titre informatif)"
        ),
    )

    class Meta:
        verbose_name = "Inscription liste d'attente"
        verbose_name_plural = "Inscriptions liste d'attente"

        constraints = [
            models.UniqueConstraint(
                fields=["numero", "ads_manager_id"],
                condition=Q(deleted_at__isnull=True),
                name="unique_waiting_list_number",
                violation_error_message=WAITING_LIST_UNIQUE_ERROR_MESSAGE,
            ),
        ]

    def __str__(self):
        return (
            f"Entrée {self.numero} de la liste d'attente de "
            f"{self.ads_manager.content_object.display_fulltext()}"
        )

    def ads_attribuee(self):
        self.motif_archivage = self.ADS_ATTRIBUEE
        self.save()
        self.delete()

    def demande_expire(self):
        return self.date_fin_validite < timezone.now().date()

    def a_jour(self):
        """Les informations de l'entrée de la liste d'attente sont considérées à
        jour si elles ont été mises à jour récemment. Sinon, il est nécessaire
        de les vérifier."""
        return self.derniere_maj >= timezone.now() - timezone.timedelta(
            days=self.UP_TO_DATE_DAYS
        )

    def calcul_status_pour_attribution(self):
        if self.status != "valid":
            return "not-valid"
        if self.date_fin_validite < timezone.now():
            return "not-valid-anymore"
        if not self.a_jour():
            return "unknown"
        return "no priority"

    def get_duplicatas(self):
        return InscriptionListeAttente.objects.exclude(pk=self.pk).filter(
            Q(numero_licence=self.numero_licence)
            | Q(nom__iexact=self.nom, prenom__iexact=self.prenom)
        )

    def is_duplicated(self):
        return self.get_duplicatas().exists()


@reversion.register
class EntreeRegistreTransaction(CharFieldsStripperMixin, SoftDeleteMixin):
    creation_date = models.DateTimeField(
        auto_now_add=True, null=False, verbose_name="Date de création de l'entrée"
    )

    derniere_maj = models.DateTimeField(
        auto_now=True,
        verbose_name="Date de la dernière mise à jour de l'entrée",
        help_text=(
            "Cette date est mise à jour automatiquement à chaque fois "
            "que l'entrée du registre est modifiée."
        ),
    )

    ads = models.ForeignKey(
        ADS,
        on_delete=models.RESTRICT,
        related_name="transactions",
        verbose_name="ADS",
    )

    date_transaction = models.DateField(
        verbose_name="Date de la transaction",
        help_text="Date effective de la cession",
        default=None,
        blank=True,
        null=True,
    )

    montant_transaction = models.DecimalField(
        blank=True,
        null=True,
        default=None,
        max_digits=12,
        decimal_places=2,
        verbose_name="Montant de la transaction",
        help_text="Montant en euros, hors taxes",
    )

    ancien_exploitant = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Ancien exploitant, Nom - Prénom ou Dénomination sociale",
    )

    nouvel_exploitant = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Nouvel exploitant, Nom - Prénom ou Dénomination sociale",
    )
    siren_nouvel_exploitant = models.CharField(
        max_length=128,
        blank=True,
        default="",
        verbose_name="Numéro SIREN",
        help_text=("9 chiffres - Obligatoire pour les personnes morales. "),
    )

    demande_cession = models.BooleanField(
        default=False, verbose_name="Demande de cession signée par le cédant"
    )

    justificatif_exploitation = models.BooleanField(
        default=False,
        verbose_name="Justificatif de l'exploitation effective et continue",
    )

    justificatif_montant = models.BooleanField(
        default=False, verbose_name="Justificatif du montant de la transaction"
    )

    kbis_ou_siren = models.BooleanField(
        default=False, verbose_name="Extrait Kbis ou justificatif SIREN (si société)"
    )

    autres_documents = models.BooleanField(default=False, verbose_name="Autres")

    autres_documents_description = models.CharField(
        max_length=255,
        default="",
        blank=True,
        verbose_name="Autres Documents",
        help_text="Précisez le(s) document(s)",
    )

    documents_complet = models.BooleanField(
        default=False,
        verbose_name="Indiquez l'état du dossier en fonction des pièces sélectionnées.",
    )

    BROUILLON = "brouillon"
    BROUILLON_DOC = "brouillon_doc"
    ENREGISTREE = "enregistree"

    STATUTS = [
        (
            BROUILLON,
            "Brouillon",
        ),
        (
            BROUILLON_DOC,
            "Brouillon",
        ),
        (ENREGISTREE, "Enregistrée"),
    ]

    statut = models.CharField(
        max_length=255,
        choices=STATUTS,
        blank=True,
        default=BROUILLON_DOC,
        verbose_name="Statut de la transaction",
    )

    @property
    def is_brouillon(self):
        return self.statut in [self.BROUILLON, self.BROUILLON_DOC]
