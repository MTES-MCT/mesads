import functools
import io
from contextlib import redirect_stderr, redirect_stdout

from django.core.management import call_command
from django.utils import timezone
from django_cron import CronJobBase, Schedule
from sentry_sdk import capture_exception

from mesads.app.services.demande_gestion import (
    notify_ads_manager_request,
    notify_demande_gestion_prefecture,
    update_statut_ads_manager_request,
    update_statut_demande_gestion_prefecture,
)
from mesads.app.services.liste_attente import (
    notification_delai_liste_attente,
    suppression_inscriptions_archivees,
)
from mesads.app.services.verification_siret import (
    verifier_siret_demandes_en_attente,
)
from mesads.users.services import (
    NOTIFICATION_BATCH_SIZE,
    delete_old_user_audit_entries,
    delete_old_users,
    notify_old_users,
)


def sentry_exceptions(func):
    @functools.wraps(func)
    def inner(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            capture_exception(e)
            raise

    return inner


class ImportDataForParis(CronJobBase):
    # Run every day
    schedule = Schedule(run_every_mins=60 * 24)

    code = (
        "import_last_update_file_from_Paris"  # unique code to represent this cron job
    )

    @sentry_exceptions
    def do(self):
        # Redirect stdout and stderr to a buffer to capture the output of the
        # command. By returning it, django-cron will log it in the database.
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            call_command("import_last_update_file_from_paris")
        return buf.getvalue()


class NotifyOldUsers(CronJobBase):
    # Run every day
    schedule = Schedule(run_every_mins=60 * 24)
    code = "notify_old_users"

    @sentry_exceptions
    def do(self):
        notified_count = notify_old_users()
        message = f"{notified_count} utilisateurs notifiés"
        if notified_count >= NOTIFICATION_BATCH_SIZE:
            message += (
                f" (limite de {NOTIFICATION_BATCH_SIZE} atteinte, "
                "la suite sera traitée au prochain passage)"
            )
        return message


class DeleteOldUsers(CronJobBase):
    # Run every day
    schedule = Schedule(run_every_mins=60 * 24)

    code = "remove_old_accounts"  # unique code to represent this cron job

    @sentry_exceptions
    def do(self):
        deleted_count = delete_old_users()
        return f"{deleted_count} utilisateurs inactifs supprimés"


class DeleteOldUserAuditEntries(CronJobBase):
    # Run every day
    schedule = Schedule(run_every_mins=60 * 24)

    code = "delete_old_user_audit_entries"  # unique code to represent this cron job

    @sentry_exceptions
    def do(self):
        deleted_count = delete_old_user_audit_entries()
        return f"{deleted_count} entrées de l'historique des connexions supprimées"


class NotificationListeAttente(CronJobBase):
    # Run every day
    schedule = Schedule(run_every_mins=60 * 24)

    code = "notify_liste_attente"  # unique code to represent this cron job

    @sentry_exceptions
    def do(self):
        notified_count = notification_delai_liste_attente()
        return f"{notified_count} gestionnaires notifiés"


class NotificationVerification(CronJobBase):
    # Run every day
    schedule = Schedule(run_every_mins=60 * 24)

    code = "notify_verifications"  # unique code to represent this cron job

    @sentry_exceptions
    def do(self):
        # Redirect stdout and stderr to a buffer to capture the output of the
        # command. By returning it, django-cron will log it in the database.

        today = timezone.localdate()
        if today.day != 15:
            return "Skipped - Notifications envoyées uniquement le 15 de chaque mois."

        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            call_command("notify_prefectures_gestionnaires")
        return buf.getvalue()


class SuppressionInscriptionsArchivees(CronJobBase):
    # Run every week
    schedule = Schedule(run_every_mins=60 * 24 * 7)

    code = "supression_inscriptions_archivees"  # unique code to represent this cron job

    @sentry_exceptions
    def do(self):
        inscriptions_count = suppression_inscriptions_archivees()
        return f"{inscriptions_count} inscriptions archivées ont été supprimées."


class NotificationExpirationDemandeGestionPrefecture(CronJobBase):
    # Tout les jours
    schedule = Schedule(run_every_mins=60 * 24)

    code = "notification_expiration_demande_gestion_prefecture"

    @sentry_exceptions
    def do(self):
        nb_notifications = notify_demande_gestion_prefecture()
        return f"{nb_notifications} ont été envoyés"


class UpdateStatutDemandeGestionPrefecture(CronJobBase):
    # Tout les jours
    schedule = Schedule(run_every_mins=60 * 24)

    code = "update_statut_demande_gestion_prefecture"

    @sentry_exceptions
    def do(self):
        nb_notifications = update_statut_demande_gestion_prefecture()
        return f"{nb_notifications} demandes ont expirés"


class NotificationExpirationADSManagerRequest(CronJobBase):
    # Tous les jours
    schedule = Schedule(run_every_mins=60 * 24)

    code = "notification_expiration_ads_manager_request"

    @sentry_exceptions
    def do(self):
        nb_notifications = notify_ads_manager_request()
        return f"{nb_notifications} notifications ont été envoyées"


class UpdateStatutADSManagerRequest(CronJobBase):
    # Tous les jours
    schedule = Schedule(run_every_mins=60 * 24)

    code = "update_statut_ads_manager_request"

    @sentry_exceptions
    def do(self):
        nb_expirees = update_statut_ads_manager_request()
        return f"{nb_expirees} demandes de gestion ADS ont expiré"


class VerificationSiretADSManagerRequest(CronJobBase):
    # Toutes les heures
    schedule = Schedule(run_every_mins=60)

    code = "verification_siret_ads_manager_request"

    @sentry_exceptions
    def do(self):
        nb_verifiees = verifier_siret_demandes_en_attente()
        return f"{nb_verifiees} SIRET de demandes de gestion ADS ont été vérifiés"
