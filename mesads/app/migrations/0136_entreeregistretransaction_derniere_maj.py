import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("app", "0135_alter_adsmanagerrequest_ads_manager_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="entreeregistretransaction",
            name="derniere_maj",
            field=models.DateTimeField(
                auto_now=True,
                default=django.utils.timezone.now,
                help_text=(
                    "Cette date est mise à jour automatiquement à chaque fois "
                    "que l'entrée du registre est modifiée."
                ),
                verbose_name="Date de la dernière mise à jour de l'entrée",
            ),
            preserve_default=False,
        ),
        # Pour les entrées existantes, la meilleure approximation de la date de
        # dernière modification est la date de création.
        migrations.RunSQL(
            "UPDATE app_entreeregistretransaction SET derniere_maj = creation_date",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
