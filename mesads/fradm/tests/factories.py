import factory

from mesads.fradm.models import EPCI, Commune, Prefecture


class PrefectureFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Prefecture

    numero = factory.Sequence(lambda n: "{:02d}".format(n + 1))
    libelle = factory.Sequence(lambda n: f"Département du {'{:02d}'.format(n + 1)}")


class EPCIFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = EPCI

    siren = factory.Sequence(lambda n: "{:08d}".format(n + 1))
    name = factory.Faker("pystr", min_chars=10, max_chars=10)
    departement = factory.Sequence(lambda n: "{:02d}".format(n + 1))


class CommuneFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Commune

    insee = factory.Sequence(lambda n: "{:08d}".format(n + 1))
    libelle = factory.Faker("pystr", min_chars=10, max_chars=10)
    departement = factory.Sequence(lambda n: "{:02d}".format(n + 1))
