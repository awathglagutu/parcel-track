from django.core.exceptions import ValidationError


class MaximumLengthValidator:
    """Upper limit on password length, so a huge input cannot tie up the password hasher.

    Listed in AUTH_PASSWORD_VALIDATORS, so it covers sign-up, rider creation, change password,
    the launcher and the Django admin alike.
    """

    def __init__(self, max_length=128):
        self.max_length = max_length

    def validate(self, password, user=None):
        if len(password) > self.max_length:
            raise ValidationError(
                f"Password cannot exceed {self.max_length} characters.", code="password_too_long"
            )

    def get_help_text(self):
        return f"Your password cannot be longer than {self.max_length} characters."
