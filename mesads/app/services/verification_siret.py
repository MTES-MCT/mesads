"""Vérification du SIRET transmis par ProConnect lors d'une demande pour devenir
gestionnaire ADS (`ADSManagerRequest`).

On compare l'établissement que l'INSEE associe au SIRET avec l'administration
demandée. Le résultat est une aide à la décision pour la préfecture, pas un
blocage : un agent peut légitimement gérer les ADS d'une administration qui
n'est pas son employeur direct (EPCI, service mutualisé, commune nouvelle...).
"""

import re

from django.contrib.contenttypes.models import ContentType
from django.db.models import Case, IntegerField, Value, When

from mesads.common.api_insee import ReponseSiret, get_etablissement
from mesads.fradm.models import EPCI, Commune

from ..models import ADSManagerRequest

CATEGORIE_JURIDIQUE_COMMUNE = "7210"

# Les établissements de Paris, Lyon et Marseille sont rattachés à
# l'arrondissement municipal, les ADS à la commune.
ARRONDISSEMENTS_MUNICIPAUX = (
    (range(75101, 75121), "75056"),  # Paris
    (range(69381, 69390), "69123"),  # Lyon
    (range(13201, 13217), "13055"),  # Marseille
)

# L'API Sirene est limitée à 30 requêtes par minute : chaque passage du cron
# reste en dessous.
VERIFICATION_SIRET_BATCH_SIZE = 25

COHERENT = ADSManagerRequest.VERIFICATION_SIRET_COHERENT
INCOHERENT = ADSManagerRequest.VERIFICATION_SIRET_INCOHERENT
NON_VERIFIABLE = ADSManagerRequest.VERIFICATION_SIRET_NON_VERIFIABLE
EN_ATTENTE = ADSManagerRequest.VERIFICATION_SIRET_EN_ATTENTE


def code_commune_sans_arrondissement(code_commune):
    if code_commune.isdigit():
        for arrondissements, code_commune_parent in ARRONDISSEMENTS_MUNICIPAUX:
            if int(code_commune) in arrondissements:
                return code_commune_parent
    return code_commune


def departement_depuis_code_commune(code_commune):
    """Les codes des communes d'outre-mer commencent par le numéro de
    département sur 3 chiffres (971, 974...), les autres sur 2 (01, 2A...)."""
    if code_commune.startswith(("97", "98")):
        return code_commune[:3]
    return code_commune[:2]


def infos_etablissement(etablissement):
    """Extrait d'une réponse de l'API Sirene les informations utiles à la
    vérification, et à l'affichage pour la préfecture."""
    unite_legale = etablissement.get("uniteLegale") or {}
    adresse = etablissement.get("adresseEtablissement") or {}
    # La période en cours est la première de la liste.
    periodes = etablissement.get("periodesEtablissement") or [{}]
    return {
        "siren": etablissement.get("siren") or "",
        "denomination": unite_legale.get("denominationUniteLegale") or "",
        "categorie_juridique": unite_legale.get("categorieJuridiqueUniteLegale") or "",
        "code_commune": adresse.get("codeCommuneEtablissement") or "",
        "libelle_commune": adresse.get("libelleCommuneEtablissement") or "",
        "etat_administratif": periodes[0].get("etatAdministratifEtablissement") or "",
    }


def _localisation(infos):
    return f"{infos['libelle_commune'] or 'commune inconnue'} ({infos['code_commune']})"


def _evaluer_commune(infos, commune):
    epci = EPCI.objects.filter(siren=infos["siren"]).first()
    if epci:
        return (
            NON_VERIFIABLE,
            f"Le SIRET est celui de l'EPCI « {epci.name} » : vérifiez que "
            f"{commune.libelle} en est membre.",
        )

    if infos["categorie_juridique"] != CATEGORIE_JURIDIQUE_COMMUNE:
        return (
            INCOHERENT,
            f"L'établissement « {infos['denomination']} » n'est pas une commune.",
        )

    code_etablissement = code_commune_sans_arrondissement(infos["code_commune"])
    if code_etablissement == code_commune_sans_arrondissement(commune.insee):
        return COHERENT, f"Établissement de la commune de {commune.libelle}."

    if (
        commune.type_commune in ("COMA", "COMD")
        and departement_depuis_code_commune(code_etablissement) == commune.departement
    ):
        return (
            NON_VERIFIABLE,
            f"{commune.libelle} est une {commune.get_type_commune_display().lower()} : "
            f"vérifiez qu'elle est rattachée à {_localisation(infos)}.",
        )

    return (
        INCOHERENT,
        f"Établissement situé à {_localisation(infos)}, demande pour "
        f"{commune.libelle} ({commune.insee}).",
    )


def _evaluer_epci(infos, epci):
    if infos["siren"] == epci.siren:
        return COHERENT, f"Établissement de l'EPCI « {epci.name} »."
    return (
        INCOHERENT,
        f"Le SIREN de l'établissement « {infos['denomination']} » "
        f"({infos['siren']}) n'est pas celui de l'EPCI ({epci.siren}).",
    )


EVALUATIONS = {
    Commune: _evaluer_commune,
    EPCI: _evaluer_epci,
}


def evaluer_etablissement(infos, administration):
    """Compare l'établissement décrit par `infos` (voir `infos_etablissement`)
    avec l'administration demandée. Renvoie un couple (statut, motif)."""
    if infos["etat_administratif"] == "F":
        return INCOHERENT, "L'établissement est fermé d'après l'INSEE."

    evaluation = EVALUATIONS.get(type(administration))
    if evaluation is None:
        return NON_VERIFIABLE, "Type d'administration non pris en charge."
    return evaluation(infos, administration)


def is_valid_siret(siret):
    return bool(re.fullmatch(r"\d{14}", siret or ""))


def verifier_siret_demande(demande):
    """Vérifie le SIRET de la demande auprès de l'INSEE et enregistre le
    résultat. Si l'API de l'INSEE est indisponible, la demande reste en
    attente de vérification et n'est pas modifiée.

    Renvoie le statut de la vérification."""
    if not demande.verification_siret_applicable:
        return demande.verification_siret

    siret = demande.siret_proconnect
    infos = {}

    if not siret:
        statut, motif = NON_VERIFIABLE, "Aucun SIRET n'a été transmis par ProConnect."
    elif not is_valid_siret(siret):
        statut, motif = INCOHERENT, "Le SIRET transmis par ProConnect est invalide."
    else:
        reponse = get_etablissement(siret)
        if reponse.statut == ReponseSiret.INDISPONIBLE:
            return EN_ATTENTE
        if reponse.statut == ReponseSiret.INCONNU:
            statut, motif = INCOHERENT, "Ce SIRET est inconnu de l'INSEE."
        elif reponse.statut == ReponseSiret.NON_DIFFUSIBLE:
            statut, motif = (
                NON_VERIFIABLE,
                "L'INSEE ne diffuse pas les données de ce SIRET.",
            )
        else:
            infos = infos_etablissement(reponse.etablissement)
            statut, motif = evaluer_etablissement(
                infos, demande.ads_manager.content_object
            )

    demande.verification_siret = statut
    demande.verification_siret_details = {"motif": motif, **infos}
    demande.save(
        update_fields=[
            "verification_siret",
            "verification_siret_details",
        ]
    )
    return statut


def demandes_a_verifier():
    """Demandes dont le SIRET n'a pas encore été vérifié, pour les communes et
    les EPCI : d'abord celles en attente, puis les
    plus récentes."""
    return (
        ADSManagerRequest.objects.filter(
            verification_siret=EN_ATTENTE,
            ads_manager__content_type__in=ContentType.objects.get_for_models(
                Commune, EPCI
            ).values(),
        )
        .select_related("ads_manager")
        .prefetch_related("ads_manager__content_object")
        .annotate(
            a_traiter=Case(
                When(statut=ADSManagerRequest.EN_ATTENTE, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
        .order_by("a_traiter", "-created_at")
    )


def verifier_siret_demandes_en_attente(limite=VERIFICATION_SIRET_BATCH_SIZE):
    """Vérifie le SIRET des ADSManagerRequest jusqu'a une valeur limite

    Renvoie le nombre de demandes vérifiées."""
    nb_verifiees = 0
    for demande in demandes_a_verifier()[:limite]:
        if verifier_siret_demande(demande) == EN_ATTENTE:
            break
        nb_verifiees += 1
    return nb_verifiees
