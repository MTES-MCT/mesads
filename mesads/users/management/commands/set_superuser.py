from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Grant or revoke superuser permissions for an existing user."

    def add_arguments(self, parser):
        parser.add_argument("email", type=str)
        parser.add_argument(
            "--revoke",
            action="store_true",
            help="Revoke superuser and staff permissions.",
        )

    def handle(self, *args, **options):
        User = get_user_model()
        email = options["email"]
        revoke = options["revoke"]

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            raise CommandError(f"User {email} does not exist.")

        user.is_staff = not revoke
        user.is_superuser = not revoke

        user.save(update_fields=["is_staff", "is_superuser"])

        if revoke:
            self.stdout.write(self.style.SUCCESS(f"Permissions revoked for {email}."))
        else:
            self.stdout.write(self.style.SUCCESS(f"Permissions granted to {email}."))
