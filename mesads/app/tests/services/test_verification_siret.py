from unittest.mock import patch

import pytest

from mesads.app.models import ADSManagerRequest
from mesads.app.services.verification_siret import (
    code_commune_sans_arrondissement,
    demandes_a_verifier,
    departement_depuis_code_commune,
    evaluer_etablissement,
    infos_etablissement,
    is_valid_siret,
    verifier_siret_demande,
    verifier_siret_demandes_en_attente,
)
from mesads.common.api_insee import ReponseSiret
from mesads.fradm.models import Aeroport
from mesads.fradm.tests.factories import (
    CommuneFactory,
    EPCIFactory,
    PrefectureFactory,
)
from mesads.users.tests.factories import UserFactory

from ..factories import ADSManagerFactory, ADSManagerRequestFactory

pytestmark = pytest.mark.django_db

GET_ETABLISSEMENT_PATH = "mesads.app.services.verification_siret.get_etablissement"
SIRET = "21350173400012"


def etablissement(
    siren="213501734",
    denomination="COMMUNE DE MELESSE",
    categorie_juridique="7210",
    code_commune="35173",
    libelle_commune="MELESSE",
    etat="A",
):
    """Réponse de l'API Sirene, réduite aux champs utilisés."""
    return {
        "siren": siren,
        "siret": siren + "00012",
        "uniteLegale": {
            "denominationUniteLegale": denomination,
            "categorieJuridiqueUniteLegale": categorie_juridique,
        },
        "adresseEtablissement": {
            "codeCommuneEtablissement": code_commune,
            "libelleCommuneEtablissement": libelle_commune,
        },
        "periodesEtablissement": [{"etatAdministratifEtablissement": etat}],
    }


def infos(**kwargs):
    return infos_etablissement(etablissement(**kwargs))


@pytest.mark.parametrize(
    "code,expected",
    [
        ("75108", "75056"),
        ("75120", "75056"),
        ("69381", "69123"),
        ("13216", "13055"),
        ("75056", "75056"),
        ("35173", "35173"),
        ("2A004", "2A004"),
        ("", ""),
    ],
)
def test_code_commune_sans_arrondissement(code, expected):
    assert code_commune_sans_arrondissement(code) == expected


@pytest.mark.parametrize(
    "code,expected",
    [("35173", "35"), ("2A004", "2A"), ("97411", "974"), ("01001", "01")],
)
def test_departement_depuis_code_commune(code, expected):
    assert departement_depuis_code_commune(code) == expected


def test_infos_etablissement_reponse_vide():
    assert infos_etablissement({}) == {
        "siren": "",
        "denomination": "",
        "categorie_juridique": "",
        "code_commune": "",
        "libelle_commune": "",
        "etat_administratif": "",
    }


# Commune


def test_commune_coherente():
    commune = CommuneFactory(insee="35173", departement="35", libelle="Melesse")
    statut, _ = evaluer_etablissement(infos(), commune)
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_COHERENT


def test_commune_arrondissement_parisien():
    paris = CommuneFactory(insee="75056", departement="75", libelle="Paris")
    statut, _ = evaluer_etablissement(
        infos(code_commune="75108", libelle_commune="PARIS 8"), paris
    )
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_COHERENT


def test_commune_differente():
    commune = CommuneFactory(insee="35238", departement="35", libelle="Rennes")
    statut, motif = evaluer_etablissement(infos(), commune)
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT
    assert "MELESSE (35173)" in motif
    assert "Rennes (35238)" in motif


def test_commune_etablissement_non_communal():
    commune = CommuneFactory(insee="35173", departement="35", libelle="Melesse")
    statut, motif = evaluer_etablissement(
        infos(categorie_juridique="5710", denomination="TAXIS SAS"), commune
    )
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT
    assert "n'est pas une commune" in motif


def test_commune_agent_epci():
    commune = CommuneFactory(insee="35173", departement="35", libelle="Melesse")
    EPCIFactory(siren="243500139", name="Rennes Métropole")
    statut, motif = evaluer_etablissement(
        infos(siren="243500139", categorie_juridique="7344", code_commune="35238"),
        commune,
    )
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_NON_VERIFIABLE
    assert "Rennes Métropole" in motif


def test_commune_deleguee():
    commune = CommuneFactory(
        insee="35001", departement="35", libelle="Ancienne", type_commune="COMD"
    )
    statut, motif = evaluer_etablissement(infos(), commune)
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_NON_VERIFIABLE
    assert "commune déléguée" in motif


def test_commune_deleguee_autre_departement():
    commune = CommuneFactory(
        insee="44001", departement="44", libelle="Ancienne", type_commune="COMD"
    )
    statut, _ = evaluer_etablissement(infos(), commune)
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT


def test_etablissement_ferme():
    commune = CommuneFactory(insee="35173", departement="35", libelle="Melesse")
    statut, motif = evaluer_etablissement(infos(etat="F"), commune)
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT
    assert "fermé" in motif


# EPCI


def test_epci_coherent():
    epci = EPCIFactory(siren="243500139")
    statut, _ = evaluer_etablissement(infos(siren="243500139"), epci)
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_COHERENT


def test_epci_incoherent():
    epci = EPCIFactory(siren="243500139")
    statut, _ = evaluer_etablissement(infos(), epci)
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT


# verifier_siret_demande


def ads_manager_melesse():
    commune = CommuneFactory(insee="35173", departement="35", libelle="Melesse")
    return ADSManagerFactory(for_object=commune)


def demande(siret=SIRET, ads_manager=None):
    return ADSManagerRequestFactory(
        user=UserFactory(),
        ads_manager=ads_manager or ads_manager_melesse(),
        siret_proconnect=siret,
        statut=ADSManagerRequest.EN_ATTENTE,
    )


def test_verifier_siret_demande_coherente():
    obj = demande()
    with patch(
        GET_ETABLISSEMENT_PATH,
        return_value=ReponseSiret(ReponseSiret.TROUVE, etablissement()),
    ) as mock:
        statut = verifier_siret_demande(obj)

    mock.assert_called_once_with(SIRET)
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_COHERENT
    obj.refresh_from_db()
    assert obj.verification_siret == ADSManagerRequest.VERIFICATION_SIRET_COHERENT
    assert obj.verification_siret_details["denomination"] == "COMMUNE DE MELESSE"
    assert obj.verification_siret_details["motif"]


@pytest.mark.parametrize(
    "reponse,expected,motif",
    [
        (
            ReponseSiret(ReponseSiret.INCONNU),
            ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT,
            "inconnu",
        ),
        (
            ReponseSiret(ReponseSiret.NON_DIFFUSIBLE),
            ADSManagerRequest.VERIFICATION_SIRET_NON_VERIFIABLE,
            "ne diffuse pas",
        ),
    ],
)
def test_verifier_siret_demande_sans_etablissement(reponse, expected, motif):
    obj = demande()
    with patch(GET_ETABLISSEMENT_PATH, return_value=reponse):
        assert verifier_siret_demande(obj) == expected

    obj.refresh_from_db()
    assert obj.verification_siret == expected
    assert motif in obj.verification_siret_details["motif"]


def test_verifier_siret_demande_api_indisponible():
    obj = demande()
    with patch(
        GET_ETABLISSEMENT_PATH,
        return_value=ReponseSiret(ReponseSiret.INDISPONIBLE),
    ):
        statut = verifier_siret_demande(obj)

    assert statut == ADSManagerRequest.VERIFICATION_SIRET_EN_ATTENTE
    obj.refresh_from_db()
    assert obj.verification_siret == ADSManagerRequest.VERIFICATION_SIRET_EN_ATTENTE
    assert obj.verification_siret_details == {}


@pytest.mark.parametrize(
    "siret,expected",
    [
        ("", ADSManagerRequest.VERIFICATION_SIRET_NON_VERIFIABLE),
        ("1234", ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT),
    ],
)
def test_verifier_siret_demande_sans_appel_insee(siret, expected):
    obj = demande(siret=siret)
    with patch(GET_ETABLISSEMENT_PATH) as mock:
        assert verifier_siret_demande(obj) == expected

    mock.assert_not_called()
    obj.refresh_from_db()
    assert obj.verification_siret == expected


def administration_non_verifiee(type_administration):
    if type_administration == "aeroport":
        return Aeroport.objects.create(name="Rennes", departement="35")
    return PrefectureFactory(numero="35")


@pytest.mark.parametrize("type_administration", ["aeroport", "prefecture"])
def test_verifier_siret_demande_non_applicable(type_administration):
    obj = demande(
        ads_manager=ADSManagerFactory(
            for_object=administration_non_verifiee(type_administration)
        )
    )
    assert not obj.verification_siret_applicable

    with patch(GET_ETABLISSEMENT_PATH) as mock:
        statut = verifier_siret_demande(obj)

    mock.assert_not_called()
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_EN_ATTENTE
    obj.refresh_from_db()
    assert obj.verification_siret_details == {}


def test_demandes_a_verifier_communes_et_epci():
    for type_administration in ("aeroport", "prefecture"):
        demande(
            ads_manager=ADSManagerFactory(
                for_object=administration_non_verifiee(type_administration)
            )
        )
    obj_commune = demande()
    obj_epci = demande(ads_manager=ADSManagerFactory(for_object=EPCIFactory()))

    assert set(demandes_a_verifier()) == {obj_commune, obj_epci}


def test_type_administration_non_pris_en_charge():
    statut, _ = evaluer_etablissement(infos(), UserFactory())
    assert statut == ADSManagerRequest.VERIFICATION_SIRET_NON_VERIFIABLE


# verifier_siret_demandes_en_attente


def test_verifier_siret_demandes_en_attente_ordre_et_limite():
    ads_manager = ads_manager_melesse()
    acceptee_recente = demande(ads_manager=ads_manager)
    a_traiter_ancienne = demande(ads_manager=ads_manager)
    a_traiter_recente = demande(ads_manager=ads_manager)
    ADSManagerRequest.objects.filter(pk=acceptee_recente.pk).update(
        statut=ADSManagerRequest.ACCEPTE
    )
    ADSManagerRequest.objects.filter(pk=a_traiter_ancienne.pk).update(
        created_at=acceptee_recente.created_at.replace(year=2020)
    )
    deja_verifiee = demande(ads_manager=ads_manager)
    deja_verifiee.verification_siret = ADSManagerRequest.VERIFICATION_SIRET_COHERENT
    deja_verifiee.save()

    coherent = ADSManagerRequest.VERIFICATION_SIRET_COHERENT
    en_attente = ADSManagerRequest.VERIFICATION_SIRET_EN_ATTENTE

    def statuts():
        return [
            ADSManagerRequest.objects.get(pk=obj.pk).verification_siret
            for obj in (a_traiter_recente, a_traiter_ancienne, acceptee_recente)
        ]

    with patch(
        GET_ETABLISSEMENT_PATH,
        return_value=ReponseSiret(ReponseSiret.TROUVE, etablissement()),
    ):
        # Les demandes à traiter par la préfecture passent en premier, même
        # plus anciennes.
        assert verifier_siret_demandes_en_attente(limite=2) == 2
        assert statuts() == [coherent, coherent, en_attente]

        # Puis les demandes déjà traitées.
        assert verifier_siret_demandes_en_attente(limite=2) == 1
        assert statuts() == [coherent, coherent, coherent]


def test_verifier_siret_demandes_en_attente_s_arrete_si_api_indisponible():
    ads_manager = ads_manager_melesse()
    demande(ads_manager=ads_manager)
    demande(ads_manager=ads_manager)

    with patch(
        GET_ETABLISSEMENT_PATH,
        return_value=ReponseSiret(ReponseSiret.INDISPONIBLE),
    ) as mock:
        assert verifier_siret_demandes_en_attente() == 0

    mock.assert_called_once()


def test_cron_verification_siret():
    from mesads.app.crons import VerificationSiretADSManagerRequest

    demande(siret="")
    assert VerificationSiretADSManagerRequest().do() == (
        "1 SIRET de demandes de gestion ADS ont été vérifiés"
    )


@pytest.mark.parametrize(
    "siret,expected",
    [("21350173400012", True), ("", False), (None, False), ("1234", False)],
)
def test_is_valid_siret(siret, expected):
    assert is_valid_siret(siret) == expected
