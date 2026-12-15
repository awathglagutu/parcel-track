import logging
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver
from axes.signals import user_locked_out

log = logging.getLogger("security")

def ip(request):
    return request.META.get("REMOTE_ADDR", "-") if request else "-"

@receiver(user_logged_in)
def ok(sender, request, user, **kw):
    log.info("LOGIN_OK user=%s role=%s ip=%s", user.username, user.role, ip(request))

@receiver(user_login_failed)
def fail(sender, credentials, request=None, **kw):
    log.warning("LOGIN_FAIL user=%s ip=%s", credentials.get("username"), ip(request))

@receiver(user_logged_out)
def out(sender, request, user, **kw):
    log.info("LOGOUT user=%s ip=%s", getattr(user, "username", "-"), ip(request))

@receiver(user_locked_out)
def locked_out(sender, request=None, username=None, ip_address=None, **kw):
    log.warning("LOCKOUT user=%s ip=%s", username, ip_address or ip(request))


# A superuser created with `createsuperuser` must be treated as an Admin in the app;
# otherwise the role defaults to "seller" and the admin lands on the seller pages.
from django.db.models.signals import pre_save  # noqa: E402
from .models import User  # noqa: E402


@receiver(pre_save, sender=User)
def superuser_is_admin(sender, instance, **kw):
    if instance.is_superuser and instance.role != User.Role.ADMIN:
        instance.role = User.Role.ADMIN
