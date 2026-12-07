import pytest

from mesads.app.models import DemandeAcces
from mesads.app.services.permissions import (
    EXPIRED,
    GRANTED,
    REFUSED,
    REVOKED,
    get_statut_transition,
)

EN_ATTENTE = DemandeAcces.EN_ATTENTE
ACCEPTE = DemandeAcces.ACCEPTE
REFUSE = DemandeAcces.REFUSE
EXPIRE = DemandeAcces.EXPIRE


@pytest.mark.parametrize(
    ("old_statut", "new_statut", "expected"),
    [
        # Création
        (None, ACCEPTE, GRANTED),
        (None, REFUSE, REFUSED),
        (None, EN_ATTENTE, None),
        # Acceptation
        (EN_ATTENTE, ACCEPTE, GRANTED),
        (REFUSE, ACCEPTE, GRANTED),
        (EXPIRE, ACCEPTE, GRANTED),
        ("", ACCEPTE, GRANTED),
        # Perte des droits
        (ACCEPTE, REFUSE, REVOKED),
        (ACCEPTE, EN_ATTENTE, REVOKED),
        (ACCEPTE, None, REVOKED),
        (ACCEPTE, EXPIRE, EXPIRED),
        # Refus sans droits préalables
        (EN_ATTENTE, REFUSE, REFUSED),
        (EXPIRE, REFUSE, REFUSED),
        ("", REFUSE, REFUSED),
        # Pas de changement de droits
        (ACCEPTE, ACCEPTE, None),
        (REFUSE, REFUSE, None),
        (REFUSE, EN_ATTENTE, None),
        (EXPIRE, EN_ATTENTE, None),
        (EN_ATTENTE, None, None),
        (REFUSE, None, None),
        (EXPIRE, None, None),
    ],
)
def test_get_statut_transition(old_statut, new_statut, expected):
    assert get_statut_transition(old_statut, new_statut) == expected
