from functools import cached_property

from django.http import Http404
from django.shortcuts import get_object_or_404

from mesads.app.models import ADSManager, ADSManagerRequest


class ADSManagerMixin:
    """
    Charge l'ADSManager depuis l'URL et expose `is_manager`.

    Règle d'accès : seul un gestionnaire (ADSManagerRequest acceptée) peut
    écrire. Tout autre profil autorisé par la route (préfecture, staff) est en
    lecture seule.
    """

    ads_manager_url_kwarg = "manager_id"
    ads_manager = None

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)

        self.ads_manager = get_object_or_404(
            ADSManager,
            pk=self.kwargs[self.ads_manager_url_kwarg],
        )

    @cached_property
    def is_manager(self):
        return ADSManagerRequest.objects.filter(
            statut=ADSManagerRequest.ACCEPTE,
            ads_manager=self.ads_manager,
            user=self.request.user,
        ).exists()

    def require_manager(self):
        if not self.is_manager:
            raise Http404

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["ads_manager"] = self.ads_manager
        context["is_manager"] = self.is_manager
        return context
