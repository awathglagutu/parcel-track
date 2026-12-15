"""Create an Admin account without putting the password on the command line.

Reads PT_ADMIN_USERNAME, PT_ADMIN_PASSWORD and optional PT_ADMIN_EMAIL from the
environment (used by the launcher), so the password never appears in the process
list or shell history. The password must pass the same validators as everyone (P2).
"""
import logging
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

log = logging.getLogger("security")


class Command(BaseCommand):
    help = "Create an Admin account from PT_ADMIN_USERNAME / PT_ADMIN_PASSWORD / PT_ADMIN_EMAIL."

    def handle(self, *args, **options):
        User = get_user_model()
        username = os.environ.get("PT_ADMIN_USERNAME", "").strip()
        password = os.environ.get("PT_ADMIN_PASSWORD", "")
        email = os.environ.get("PT_ADMIN_EMAIL", "").strip()

        if not username or not password:
            raise CommandError("Username and password are required.")
        if len(username) > 150:
            raise CommandError("Username must be 150 characters or fewer.")
        try:
            User.username_validator(username)
        except ValidationError:
            raise CommandError("Username may contain only letters, digits and @ . + - _")
        if User.objects.filter(username__iexact=username).exists():
            raise CommandError("That username is already taken.")
        if email:
            try:
                validate_email(email)
            except ValidationError:
                raise CommandError("Enter a valid email address or leave it blank.")
        if len(password) > 128:
            raise CommandError("Password cannot exceed 128 characters.")
        candidate = User(username=username, email=email)
        try:
            validate_password(password, user=candidate)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages))

        User.objects.create_superuser(username=username, email=email, password=password)
        log.info("ADMIN_CREATE user=%s source=launcher", username)
        self.stdout.write(self.style.SUCCESS(f"Admin account '{username}' created."))
