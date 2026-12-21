import logging
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .decorators import role_required
from .forms import ChangePasswordForm, RiderCreateForm, SellerRegisterForm
from .models import User
from .signals import ip

log = logging.getLogger("security")

ROLE_HOME = {
    "seller": "seller_home",
    "rider": "rider_home",
    "admin": "admin_home",
}


def root_redirect(request):
    if request.user.is_authenticated:
        return redirect(ROLE_HOME.get(request.user.role, "login"))
    return redirect("login")


def register(request):
    form = SellerRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        log.info("SELLER_REGISTER user=%s ip=%s", user.username, ip(request))
        return redirect("login")
    return render(request, "accounts/register.html", {"form": form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect(ROLE_HOME.get(request.user.role, "root"))
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)                 # verifies hash earlier, cycles session key here
        return redirect(ROLE_HOME.get(user.role, "login"))
    return render(request, "accounts/login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)                          # flushes the session
    return redirect("login")


@role_required("seller")
def seller_home(request):
    return render(request, "accounts/home.html", {"role": "Seller"})


@role_required("rider")
def rider_home(request):
    return render(request, "accounts/home.html", {"role": "Rider"})


@role_required("admin")
def admin_home(request):
    riders = User.objects.filter(role=User.Role.RIDER).order_by("username")
    sellers = User.objects.filter(role=User.Role.SELLER).order_by("username")
    return render(request, "accounts/home.html", {"role": "Admin", "riders": riders, "sellers": sellers})


@role_required("admin")
def create_rider(request):
    form = RiderCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        rider = form.save()
        log.info("RIDER_CREATE admin=%s rider=%s ip=%s", request.user.username, rider.username, ip(request))
        return redirect("admin_home")
    return render(request, "accounts/create_rider.html", {"form": form})


@login_required
def change_password(request):
    if not request.user.is_active:
        raise PermissionDenied
    if request.method == "POST":
        form = ChangePasswordForm(user=request.user, data=request.POST)
        if form.is_valid():
            form.save()
            update_session_auth_hash(request, form.user)
            log.info("PASSWORD_CHANGE_OK user=%s ip=%s", request.user.username, ip(request))
            messages.success(request, "Your password has been changed successfully.")
            return redirect(ROLE_HOME.get(request.user.role, "login"))
        else:
            log.warning("PASSWORD_CHANGE_FAIL user=%s ip=%s", request.user.username, ip(request))
    else:
        form = ChangePasswordForm(user=request.user)
    return render(request, "accounts/change_password.html", {"form": form})


def _end_sessions(account):
    """Log the account out everywhere, so an old session cannot come back if it is enabled again."""
    for session in Session.objects.filter(expire_date__gt=timezone.now()):
        if session.get_decoded().get("_auth_user_id") == str(account.pk):
            session.delete()


@role_required("admin")
@require_POST
def toggle_rider_active(request, rider_id):
    """Enable/disable a Rider or Seller account (P1: disable riders who leave; P5: lock compromised accounts).
    Admin accounts cannot be toggled here, so an admin cannot lock themselves or another admin out."""
    account = get_object_or_404(User, id=rider_id, role__in=[User.Role.RIDER, User.Role.SELLER])
    account.is_active = not account.is_active
    account.save(update_fields=["is_active"])
    if not account.is_active:
        _end_sessions(account)
    status_str = "active" if account.is_active else "disabled"
    log.info("ACCOUNT_STATUS_CHANGE admin=%s user=%s role=%s status=%s ip=%s",
             request.user.username, account.username, account.role, status_str, ip(request))
    messages.success(request, f"{account.get_role_display()} '{account.username}' is now {status_str}.")
    if account.role == User.Role.RIDER and not account.is_active:
        waiting = account.assigned_parcels.filter(status__in=["Assigned", "Out for Delivery"]).count()
        if waiting:
            messages.warning(request, f"{waiting} undelivered parcel(s) are still with '{account.username}'. "
                                      "Reassign them on the Parcel dashboard.")
    return redirect("admin_home")


def permission_denied_view(request, exception=None):
    log.warning("PERMISSION_DENIED user=%s path=%s ip=%s", getattr(request.user, "username", "anonymous"), request.path, ip(request))
    return render(request, "accounts/403.html", {"message": "Access denied. You do not have permission to access this page."}, status=403)


def not_found_view(request, exception=None):
    return render(request, "accounts/404.html", {"message": "The requested resource could not be found."}, status=404)


def server_error_view(request):
    log.error("SERVER_ERROR path=%s ip=%s", request.path, ip(request))
    return render(request, "accounts/500.html", {"message": "An internal server error occurred. Please contact the administrator."}, status=500)
