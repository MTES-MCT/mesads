from datetime import date

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import transaction

from mesads.common.mail import envoi_email

from ..models import ADSManagerRequest, DemandeGestionPrefecture
from .permissions import log_demande_acces_change


def notify_demande_gestion_prefecture():
    today = date.today()
    nombre_notifications = 0
    for demande in DemandeGestionPrefecture.objects.filter(
        statut=DemandeGestionPrefecture.ACCEPTE,
        expire_at__gte=today,
        expire_at__lte=today + relativedelta(months=1),
        notified=False,
    ):
        envoi_email(
            content_template_txt="demande_gestion_prefecture/email_demande_gestion_prefecture_expiration_content.txt",
            content_template_mjml="demande_gestion_prefecture/email_demande_gestion_prefecture_expiration_content.mjml",
            context={"demande": demande, "base_url": settings.MESADS_BASE_URL},
            destinataires=[demande.user.email],
            sujet="Mes ADS - Renouvellement de vos droits d'accès.",
        )
        demande.notified = True
        demande.save(update_fields=["notified"])
        nombre_notifications += 1
    return nombre_notifications


def _expire_demandes(queryset):
    """Passe au statut EXPIRE les demandes acceptées dont la date d'expiration
    est dépassée, et journalise la perte des droits correspondante."""
    model = queryset.model
    with transaction.atomic():
        demandes = list(
            queryset.filter(statut=model.ACCEPTE, expire_at__lt=date.today())
        )
        model.objects.filter(pk__in=[demande.pk for demande in demandes]).update(
            statut=model.EXPIRE
        )
        for demande in demandes:
            demande.statut = model.EXPIRE
            log_demande_acces_change(demande, old_statut=model.ACCEPTE)
    return len(demandes)


def update_statut_demande_gestion_prefecture():
    return _expire_demandes(
        DemandeGestionPrefecture.objects.select_related(
            "user", "administrator__prefecture"
        )
    )


def notify_ads_manager_request():
    today = date.today()
    nombre_notifications = 0
    for demande in ADSManagerRequest.objects.filter(
        statut=ADSManagerRequest.ACCEPTE,
        expire_at__gte=today,
        expire_at__lte=today + relativedelta(months=1),
        notified=False,
    ).select_related("user", "ads_manager"):
        envoi_email(
            content_template_txt="pages/email_ads_manager_request_expiration_content.txt",
            content_template_mjml="pages/email_ads_manager_request_expiration_content.mjml",
            context={"demande": demande, "base_url": settings.MESADS_BASE_URL},
            destinataires=[demande.user.email],
            sujet="Mes ADS - Renouvellement de vos droits d'accès.",
        )
        demande.notified = True
        demande.save(update_fields=["notified"])
        nombre_notifications += 1
    return nombre_notifications


def update_statut_ads_manager_request():
    return _expire_demandes(
        ADSManagerRequest.objects.select_related(
            "user", "ads_manager__content_type"
        ).prefetch_related("ads_manager__content_object")
    )
