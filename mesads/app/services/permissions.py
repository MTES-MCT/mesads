"""Journalisation des changements d'accès aux ADS (gestionnaire d'administration,
gestionnaire de préfecture, lecture seule) dans `PermissionAuditEntry`."""

from mesads.users.models import PermissionAuditEntry
from mesads.users.services import log_permission_change

from ..models import (
    ADSManagerRequest,
    DemandeAcces,
    DemandeAccesLectureSeule,
    DemandeGestionPrefecture,
)

GRANTED = "granted"
REFUSED = "refused"
REVOKED = "revoked"
EXPIRED = "expired"
RENEWED = "renewed"

Action = PermissionAuditEntry.Action

ACCESS_ACTIONS = {
    ADSManagerRequest: {
        GRANTED: Action.ADS_MANAGER_GRANTED,
        REFUSED: Action.ADS_MANAGER_REFUSED,
        REVOKED: Action.ADS_MANAGER_REVOKED,
        EXPIRED: Action.ADS_MANAGER_EXPIRED,
        RENEWED: Action.ADS_MANAGER_RENEWED,
    },
    DemandeGestionPrefecture: {
        GRANTED: Action.PREFECTURE_MANAGER_GRANTED,
        REFUSED: Action.PREFECTURE_MANAGER_REFUSED,
        REVOKED: Action.PREFECTURE_MANAGER_REVOKED,
        EXPIRED: Action.PREFECTURE_MANAGER_EXPIRED,
        RENEWED: Action.PREFECTURE_MANAGER_RENEWED,
    },
    DemandeAccesLectureSeule: {
        GRANTED: Action.READ_ONLY_GRANTED,
        REFUSED: Action.READ_ONLY_REFUSED,
        REVOKED: Action.READ_ONLY_REVOKED,
        EXPIRED: Action.READ_ONLY_EXPIRED,
        RENEWED: Action.READ_ONLY_RENEWED,
    },
}


def get_statut_transition(old_statut, new_statut):
    """Évènement à journaliser lors du passage d'une demande de `old_statut` à
    `new_statut`, ou `None` s'il n'y a rien à journaliser.

    `old_statut` vaut `None` si la demande vient d'être créée, `new_statut`
    vaut `None` si elle vient d'être supprimée.

    Le renouvellement n'est pas un changement de statut (ou alors
    EXPIRE → ACCEPTE, indiscernable d'une nouvelle acceptation) : il est
    journalisé explicitement par `renouvelle_demande_acces`."""
    if old_statut == new_statut:
        return None
    if new_statut == DemandeAcces.ACCEPTE:
        return GRANTED
    if old_statut == DemandeAcces.ACCEPTE:
        return EXPIRED if new_statut == DemandeAcces.EXPIRE else REVOKED
    if new_statut == DemandeAcces.REFUSE:
        return REFUSED
    return None


def demande_acces_details(demande):
    if isinstance(demande, ADSManagerRequest):
        ads_manager = demande.ads_manager
        details = {
            "ads_manager_request_id": demande.pk,
            "ads_manager_id": ads_manager.pk,
            "administration": ads_manager.content_object.display_text(),
        }
    else:
        details = {
            "demande_id": demande.pk,
            "administrator_id": demande.administrator_id,
            "prefecture": str(demande.administrator.prefecture),
        }
    if demande.expire_at:
        details["expire_at"] = demande.expire_at.isoformat()
    return details


def _log(demande, event, actor, request, **extra):
    return log_permission_change(
        ACCESS_ACTIONS[type(demande)][event],
        demande.user,
        actor=actor,
        request=request,
        **demande_acces_details(demande),
        **extra,
    )


def log_demande_acces_change(
    demande, old_statut, actor=None, request=None, deleted=False
):
    """Journalise le changement de statut d'une demande d'accès, s'il modifie
    les droits de l'utilisateur. À appeler après la modification de
    `demande.statut` (ou avant la suppression de la demande, avec
    `deleted=True`)."""
    new_statut = None if deleted else demande.statut
    event = get_statut_transition(old_statut, new_statut)
    if event is None:
        return None
    extra = {"deleted": True} if deleted else {}
    return _log(demande, event, actor, request, **extra)


def renouvelle_demande_acces(demande, actor=None, request=None):
    """Renouvelle une demande d'accès et journalise le renouvellement."""
    old_statut, old_expire_at = demande.statut, demande.expire_at
    demande.renouvelle()
    return _log(
        demande,
        RENEWED,
        actor,
        request,
        previous_statut=old_statut,
        previous_expire_at=old_expire_at.isoformat() if old_expire_at else None,
    )
