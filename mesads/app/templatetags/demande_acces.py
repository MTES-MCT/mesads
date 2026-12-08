from django import template

from mesads.app.models import DemandeAcces

register = template.Library()


@register.inclusion_tag("app/demande_acces/statut_demande_acces.html")
def statut_demande(obj):
    if obj.statut == DemandeAcces.ACCEPTE:
        return {
            "class": "fr-badge--success",
            "text": obj.get_statut_display(),
            "demande_renouvellement": obj.demande_renouvellement,
        }
    elif obj.statut == DemandeAcces.EXPIRE:
        return {
            "class": "fr-badge--warning",
            "text": obj.get_statut_display(),
            "demande_renouvellement": obj.demande_renouvellement,
        }
    elif obj.statut == DemandeAcces.REFUSE:
        return {"class": "fr-badge--error", "text": obj.get_statut_display()}
    else:
        return {"class": "fr-badge--info", "text": obj.get_statut_display()}
