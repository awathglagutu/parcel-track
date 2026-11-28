from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = 'accounts'

    def ready(self):
        from . import signals  # noqa: F401
        try:
            from axes.handlers.database import AxesDatabaseHandler
            orig_login = AxesDatabaseHandler.user_logged_in
            orig_logout = AxesDatabaseHandler.user_logged_out

            def safe_user_logged_in(self, sender, request, user, **kwargs):
                if request is None or not hasattr(request, "axes_ip_address"):
                    return
                return orig_login(self, sender, request, user, **kwargs)

            def safe_user_logged_out(self, sender, request, user, **kwargs):
                if request is None or not hasattr(request, "axes_ip_address"):
                    return
                return orig_logout(self, sender, request, user, **kwargs)

            AxesDatabaseHandler.user_logged_in = safe_user_logged_in
            AxesDatabaseHandler.user_logged_out = safe_user_logged_out
        except Exception:
            pass
