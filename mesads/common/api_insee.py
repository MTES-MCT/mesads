import logging
from dataclasses import dataclass, field

import requests
from django.conf import settings
from django.core.exceptions import ValidationError

SIRENE_SIRET_URL = "https://api.insee.fr/api-sirene/3.11/siret/{siret}"


@dataclass
class ReponseSiret:
    """Résultat d'un appel de l'API Sirene pour un SIRET.

    `statut` vaut :
    - TROUVE : l'établissement existe, ses données sont dans `etablissement` ;
    - INCONNU : l'INSEE ne connaît pas ce SIRET ;
    - NON_DIFFUSIBLE : le SIRET existe mais ses données ne sont pas publiques ;
    - INDISPONIBLE : l'API n'a pas pu répondre (pas de clé, timeout, quota
      atteint, erreur inattendue).
    """

    TROUVE = "TROUVE"
    INCONNU = "INCONNU"
    NON_DIFFUSIBLE = "NON_DIFFUSIBLE"
    INDISPONIBLE = "INDISPONIBLE"

    statut: str
    etablissement: dict = field(default_factory=dict)


def get_etablissement(siret: str, timeout: float = 1) -> ReponseSiret:
    """Interroge l'API Sirene pour le SIRET `siret`. Ne lève pas d'exception :
    les erreurs réseau ou de l'API sont journalisées et renvoyées avec le
    statut INDISPONIBLE."""
    if not settings.INSEE_TOKEN:
        return ReponseSiret(ReponseSiret.INDISPONIBLE)

    try:
        resp = requests.get(
            SIRENE_SIRET_URL.format(siret=siret),
            headers={"X-INSEE-Api-Key-Integration": settings.INSEE_TOKEN},
            timeout=timeout,
        )
    except requests.exceptions.Timeout:
        logging.exception("Timeout while querying the INSEE API for a SIRET.")
        return ReponseSiret(ReponseSiret.INDISPONIBLE)
    except requests.exceptions.RequestException:
        logging.exception("Unknown error while querying the INSEE API for a SIRET.")
        return ReponseSiret(ReponseSiret.INDISPONIBLE)

    try:
        resp_json = resp.json()
    except requests.exceptions.JSONDecodeError:
        resp_json = {}
    if not isinstance(resp_json, dict):
        resp_json = {}

    if 200 <= resp.status_code < 300:
        return ReponseSiret(ReponseSiret.TROUVE, resp_json.get("etablissement") or {})

    if resp.status_code == 404:
        return ReponseSiret(ReponseSiret.INCONNU)

    if resp.status_code == 429:
        logging.info(f"INSEE API rate limit reached, could not query SIRET {siret}")
        return ReponseSiret(ReponseSiret.INDISPONIBLE)

    # "La loi permet aux personnes physiques de s'opposer à la diffusion de
    # leurs données: les siren et siret correspondants sont alors qualifiés de
    # «non-diffusibles»."
    if resp.status_code == 403 and "non diffusable" in resp_json.get("header", {}).get(
        "message", ""
    ):
        return ReponseSiret(ReponseSiret.NON_DIFFUSIBLE)

    # Cas inconnu, journalisé dans Sentry pour investigation.
    logging.error(
        "Unknown return value from INSEE API while querying a SIRET",
        extra={
            "insee": siret,
            "resp_status_code": resp.status_code,
            "resp": resp.text,
        },
    )
    return ReponseSiret(ReponseSiret.INDISPONIBLE)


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
