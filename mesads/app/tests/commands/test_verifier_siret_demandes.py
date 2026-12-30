from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command

from mesads.app.models import ADSManagerRequest
from mesads.common.api_insee import ReponseSiret
from mesads.fradm.tests.factories import CommuneFactory
from mesads.users.tests.factories import UserFactory

from ..factories import ADSManagerFactory, ADSManagerRequestFactory

pytestmark = pytest.mark.django_db

GET_ETABLISSEMENT_PATH = "mesads.app.services.verification_siret.get_etablissement"
SLEEP_PATH = "mesads.app.management.commands.verifier_siret_demandes.time.sleep"
SIRET = "21350173400012"

TROUVE = ReponseSiret(
    ReponseSiret.TROUVE,
    {
        "siren": "213501734",
        "uniteLegale": {
            "denominationUniteLegale": "COMMUNE DE MELESSE",
            "categorieJuridiqueUniteLegale": "7210",
        },
        "adresseEtablissement": {
            "codeCommuneEtablissement": "35173",
            "libelleCommuneEtablissement": "MELESSE",
        },
        "periodesEtablissement": [{"etatAdministratifEtablissement": "A"}],
    },
)
INDISPONIBLE = ReponseSiret(ReponseSiret.INDISPONIBLE)


@pytest.fixture(autouse=True)
def insee_token(settings):
    settings.INSEE_TOKEN = "fake-token"


@pytest.fixture
def ads_manager():
    commune = CommuneFactory(insee="35173", departement="35", libelle="Melesse")
    return ADSManagerFactory(for_object=commune)


def demande(ads_manager, siret=SIRET, statut=ADSManagerRequest.ACCEPTE):
    return ADSManagerRequestFactory(
        user=UserFactory(),
        ads_manager=ads_manager,
        siret_proconnect=siret,
        statut=statut,
    )


def run(*args):
    out, err = StringIO(), StringIO()
    call_command("verifier_siret_demandes", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def verifications():
    return list(
        ADSManagerRequest.objects.order_by("pk").values_list(
            "verification_siret", flat=True
        )
    )


def test_sans_token(settings):
    settings.INSEE_TOKEN = None
    with pytest.raises(CommandError, match="INSEE_TOKEN"):
        run()


def test_verifie_toutes_les_demandes(ads_manager):
    demande(ads_manager)
    demande(ads_manager, statut=ADSManagerRequest.EN_ATTENTE)
    demande(ads_manager, siret="")

    with (
        patch(GET_ETABLISSEMENT_PATH, return_value=TROUVE) as mock_insee,
        patch(SLEEP_PATH) as mock_sleep,
    ):
        out, _ = run()

    # La demande sans SIRET est laissée au cron.
    assert verifications() == [
        ADSManagerRequest.VERIFICATION_SIRET_COHERENT,
        ADSManagerRequest.VERIFICATION_SIRET_COHERENT,
        ADSManagerRequest.VERIFICATION_SIRET_EN_ATTENTE,
    ]
    assert mock_insee.call_count == 2
    assert [c.args for c in mock_sleep.call_args_list] == [(2.1,), (2.1,)]
    assert "2 demandes à vérifier" in out
    assert "Terminé : 2 demandes vérifiées" in out


def test_ignore_les_demandes_deja_verifiees(ads_manager):
    deja_verifiee = demande(ads_manager)
    deja_verifiee.verification_siret = ADSManagerRequest.VERIFICATION_SIRET_COHERENT
    deja_verifiee.save()

    with patch(GET_ETABLISSEMENT_PATH) as mock_insee, patch(SLEEP_PATH):
        out, _ = run()

    mock_insee.assert_not_called()
    assert "0 demandes à vérifier" in out


def test_reessaie_si_insee_indisponible(ads_manager):
    demande(ads_manager)

    with (
        patch(GET_ETABLISSEMENT_PATH, side_effect=[INDISPONIBLE, TROUVE]),
        patch(SLEEP_PATH) as mock_sleep,
    ):
        _, err = run()

    assert verifications() == [ADSManagerRequest.VERIFICATION_SIRET_COHERENT]
    assert mock_sleep.call_args_list[0].args == (60,)
    assert "essai 1/5" in err


def test_abandonne_si_insee_reste_indisponible(ads_manager):
    demande(ads_manager)

    with (
        patch(GET_ETABLISSEMENT_PATH, return_value=INDISPONIBLE) as mock_insee,
        patch(SLEEP_PATH) as mock_sleep,
        pytest.raises(CommandError, match="après 5 essais"),
    ):
        run()

    assert mock_insee.call_count == 5
    assert mock_sleep.call_count == 4
    assert verifications() == [ADSManagerRequest.VERIFICATION_SIRET_EN_ATTENTE]
