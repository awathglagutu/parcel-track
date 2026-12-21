import logging
import secrets
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User
from accounts.signals import ip

from .forms import (
    AssignRiderForm,
    ParcelRegisterForm,
    ParcelSearchForm,
    ProofOfDeliveryForm,
    StatusUpdateForm,
    TrackingForm,
)
from .models import DeliveryHistory, Parcel, ProofOfDelivery

log = logging.getLogger("security")
error_log = logging.getLogger("parceltrack.errors")  # stack traces go to error.log, not security.log


# ---------------------------------------------------------------------------
# Tracking-number generation (cryptographic, non-guessable)
# ---------------------------------------------------------------------------
def _generate_tracking_number():
    """Generate a TRK- prefixed tracking number using the secrets module."""
    while True:
        token = secrets.token_hex(5).upper()  # 10 hex chars
        tracking = f"TRK-{token}"
        if not Parcel.objects.filter(tracking_number=tracking).exists():
            return tracking


# ===========================================================================
# SELLER VIEWS  (Module 2 ported from Flask -> Django)
# ===========================================================================

@role_required("seller")
def register_parcel(request):
    """Seller registers a new parcel."""
    form = ParcelRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        parcel = form.save(commit=False)
        parcel.tracking_number = _generate_tracking_number()
        parcel.seller = request.user
        parcel.status = "Registered"
        parcel.save()

        DeliveryHistory.objects.create(
            parcel=parcel,
            status="Registered",
            updated_by=request.user,
        )

        log.info(
            "PARCEL_REGISTER tracking=%s seller=%s ip=%s",
            parcel.tracking_number,
            request.user.username,
            ip(request),
        )
        messages.success(
            request,
            f"Parcel registered successfully! Tracking number: {parcel.tracking_number}",
        )
        return redirect("my_parcels")

    return render(request, "delivery/register_parcel.html", {"form": form})


def _filter_parcels(request, parcels):
    """Apply the validated search/status filter. Invalid input returns no rows plus an error."""
    form = ParcelSearchForm(request.GET or None)
    if form.is_bound and not form.is_valid():
        return parcels.none(), form
    if form.is_bound:
        query = form.cleaned_data.get("search")
        status = form.cleaned_data.get("status")
        if query:
            parcels = parcels.filter(
                Q(tracking_number__icontains=query) | Q(recipient_name__icontains=query)
            )
        if status:
            parcels = parcels.filter(status=status)
    return parcels, form


@role_required("seller")
def my_parcels(request):
    """Seller views and searches their own parcels (IDOR-safe: filtered by owner first)."""
    parcels = Parcel.objects.filter(seller=request.user).order_by("-created_at")
    parcels, form = _filter_parcels(request, parcels)
    page = Paginator(parcels, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "delivery/my_parcels.html",
        {
            "page": page,
            "parcels": page.object_list,
            "form": form,
            "search_query": form.data.get("search", "") if form.is_bound else "",
            "status_filter": form.data.get("status", "") if form.is_bound else "",
            "status_choices": Parcel.STATUS_CHOICES,
        },
    )


# ===========================================================================
# PARCEL DETAIL (Seller own / Rider assigned / Admin all)
# ===========================================================================

def _can_view_parcel(user, parcel):
    if user.role == User.Role.ADMIN:
        return True
    if user.role == User.Role.SELLER:
        return parcel.seller_id == user.id
    if user.role == User.Role.RIDER:
        return parcel.assigned_rider_id == user.id
    return False


@role_required("seller", "rider", "admin")
def parcel_detail(request, parcel_id):
    """Full parcel details incl. address. Ownership is checked on the server for every ID."""
    parcel = get_object_or_404(
        Parcel.objects.select_related("seller", "assigned_rider"), pk=parcel_id
    )
    if not _can_view_parcel(request.user, parcel):
        log.warning(
            "IDOR_BLOCKED parcel_id=%s user=%s role=%s ip=%s",
            parcel_id, request.user.username, request.user.role, ip(request),
        )
        # Same 404 as a missing parcel, so IDs of other people's parcels are not confirmed.
        raise Http404
    history = parcel.history.select_related("updated_by").order_by("updated_at")
    return render(
        request,
        "delivery/parcel_detail.html",
        {
            "parcel": parcel,
            "history": history,
            "has_proof": ProofOfDelivery.objects.filter(parcel=parcel).exists(),
            "riders": User.objects.filter(role=User.Role.RIDER, is_active=True).order_by("username")
            if request.user.role == User.Role.ADMIN else None,
            "can_assign": parcel.can_assign_rider,
        },
    )


# ===========================================================================
# PUBLIC TRACKING  (No login required)
# ===========================================================================

NOT_FOUND_MSG = "Tracking number not found. Check the number on your receipt and try again."


def _track_rate_limited(request):
    """Per-IP counter in the cache; blocks enumeration of tracking numbers."""
    key = f"track-rate:{ip(request)}"
    window = settings.TRACK_RATE_WINDOW_SECONDS
    cache.add(key, 0, window)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window)
        count = 1
    return count > settings.TRACK_RATE_LIMIT


def _track(request, raw_value):
    if _track_rate_limited(request):
        log.warning("TRACK_RATE_LIMIT ip=%s", ip(request))
        return render(
            request,
            "delivery/track.html",
            {"error": "Too many lookups. Wait a minute and try again.", "form": TrackingForm()},
            status=429,
        )

    form = TrackingForm({"tracking_number": raw_value})
    if not form.is_valid():
        log.info("TRACK_BAD_FORMAT ip=%s", ip(request))
        return render(request, "delivery/track.html", {"form": form}, status=400)

    tracking_number = form.cleaned_data["tracking_number"]
    parcel = Parcel.objects.filter(tracking_number=tracking_number).only("id", "tracking_number", "status").first()
    if not parcel:
        log.info("TRACK_NOT_FOUND ip=%s", ip(request))
        return render(request, "delivery/track.html", {"error": NOT_FOUND_MSG, "form": form}, status=404)

    # Only status + timestamp are read; name, phone, address are never loaded here.
    history = list(parcel.history.order_by("updated_at").values_list("status", "updated_at"))
    return render(
        request,
        "delivery/track.html",
        {
            "form": form,
            "tracking_number": parcel.tracking_number,
            "current_status": parcel.status,
            "history": history,
            "steps": _progress_steps(parcel.status),
        },
    )


def _progress_steps(current):
    order = ["Registered", "Assigned", "Out for Delivery", "Delivered"]
    final = "Failed" if current == "Failed" else "Delivered"
    labels = order[:3] + [final]
    reached = labels.index(current) if current in labels else 0
    return [{"label": l, "done": i <= reached, "current": i == reached} for i, l in enumerate(labels)]


def public_track(request):
    """Public tracking form (no login). Uses ?tracking_number=."""
    raw = request.GET.get("tracking_number")
    if raw is not None:
        return _track(request, raw)
    return render(request, "delivery/track.html", {"form": TrackingForm()})


def public_track_result(request, tracking_number):
    """Public tracking result by path — shows ONLY status history, never PII."""
    return _track(request, tracking_number)


# ===========================================================================
# ADMIN VIEWS  (Module 3 — Admin Dashboard & Assignment)
# ===========================================================================

@role_required("admin")
def admin_dashboard(request):
    """Admin dashboard: parcel counts by status plus a searchable, paginated list."""
    parcels = Parcel.objects.select_related("seller", "assigned_rider").order_by("-created_at")
    parcels, form = _filter_parcels(request, parcels)
    page = Paginator(parcels, 25).get_page(request.GET.get("page"))

    counts = Parcel.objects.aggregate(
        registered=Count("pk", filter=Q(status="Registered")),
        assigned=Count("pk", filter=Q(status="Assigned")),
        out_for_delivery=Count("pk", filter=Q(status="Out for Delivery")),
        delivered=Count("pk", filter=Q(status="Delivered")),
        failed=Count("pk", filter=Q(status="Failed")),
        total=Count("pk"),
    )
    status_cards = [
        ("Registered", counts["registered"]),
        ("Assigned", counts["assigned"]),
        ("Out for Delivery", counts["out_for_delivery"]),
        ("Delivered", counts["delivered"]),
        ("Failed", counts["failed"]),
    ]

    riders = User.objects.filter(role=User.Role.RIDER, is_active=True).order_by("username")

    return render(
        request,
        "delivery/admin_dashboard.html",
        {
            "page": page,
            "parcels": page.object_list,
            "counts": counts,
            "status_cards": status_cards,
            "riders": riders,
            "form": form,
            "search_query": form.data.get("search", "") if form.is_bound else "",
            "status_filter": form.data.get("status", "") if form.is_bound else "",
            "status_choices": Parcel.STATUS_CHOICES,
        },
    )


@role_required("admin")
@require_POST
def assign_rider(request, parcel_id):
    """Admin assigns a rider to a parcel. The check and the change happen under one lock."""
    form = AssignRiderForm(request.POST)
    with transaction.atomic():
        parcel = get_object_or_404(Parcel.objects.select_for_update(), pk=parcel_id)
        if request.POST.get("next") == "detail":
            back = redirect("parcel_detail", parcel_id=parcel.pk)
        else:
            back = redirect("admin_dashboard")

        if not parcel.can_assign_rider:
            # Server-side rule: delivered / out-for-delivery parcels cannot be reassigned.
            messages.error(request, f"Parcel {parcel.tracking_number} is {parcel.status} and cannot be reassigned.")
            return back
        if not form.is_valid():
            messages.error(request, "Invalid rider selection.")
            return back
        rider = form.cleaned_data["rider"]
        if parcel.status == "Assigned" and parcel.assigned_rider_id == rider.pk:
            # Nothing changes, so no extra entry in the status history.
            messages.info(request, f"Parcel {parcel.tracking_number} is already assigned to {rider.username}.")
            return back

        parcel.assigned_rider = rider
        parcel.status = "Assigned"
        parcel.save(update_fields=["assigned_rider", "status"])
        DeliveryHistory.objects.create(parcel=parcel, status="Assigned", updated_by=request.user)

    log.info(
        "PARCEL_ASSIGN tracking=%s rider=%s admin=%s ip=%s",
        parcel.tracking_number,
        rider.username,
        request.user.username,
        ip(request),
    )
    messages.success(request, f"Parcel {parcel.tracking_number} assigned to rider {rider.username}.")
    return back


# ===========================================================================
# RIDER VIEWS  (Module 3 — Delivery Updates)
# ===========================================================================

@role_required("rider")
def rider_dashboard(request):
    """Rider views only their assigned parcels."""
    parcels = Parcel.objects.filter(assigned_rider=request.user).order_by("-created_at")
    context = {
        "parcels": parcels,
        "active_parcels": parcels.filter(status__in=["Assigned", "Out for Delivery"]),
        "done_parcels": parcels.filter(status__in=["Delivered", "Failed"])[:30],
        "assigned_count": parcels.filter(status="Assigned").count(),
        "out_count": parcels.filter(status="Out for Delivery").count(),
        "delivered_count": parcels.filter(status="Delivered").count(),
        "failed_count": parcels.filter(status="Failed").count(),
    }
    return render(request, "delivery/rider_dashboard.html", context)


ALLOWED_TRANSITIONS = {
    "Assigned": ("Out for Delivery",),
    "Out for Delivery": ("Delivered", "Failed"),
}


def _save_photo(parcel, rider, photo):
    """Store the photo for this delivery attempt. A parcel has one photo: a new attempt after a
    failed one replaces it. The old file is removed only once the database change is committed."""
    proof = ProofOfDelivery.objects.filter(parcel=parcel).first() or ProofOfDelivery(parcel=parcel)
    storage, old_name = proof.photo.storage, proof.photo.name
    proof.uploaded_by = rider
    proof.uploaded_at = timezone.now()
    proof.photo.save(photo.name, photo, save=False)
    try:
        proof.save()
    except Exception:
        storage.delete(proof.photo.name)
        raise
    if old_name:
        transaction.on_commit(lambda: storage.delete(old_name))
    return proof


def _change_status(request, parcel_id, new_status, photo=None):
    """Move one of the rider's own parcels to new_status. Returns False if that step is not allowed."""
    proof = None
    try:
        with transaction.atomic():
            parcel = get_object_or_404(
                Parcel.objects.select_for_update(),
                pk=parcel_id,
                assigned_rider=request.user,
            )
            if new_status not in ALLOWED_TRANSITIONS.get(parcel.status, ()):
                return False
            if photo:
                proof = _save_photo(parcel, request.user, photo)
            parcel.status = new_status
            parcel.save(update_fields=["status"])
            DeliveryHistory.objects.create(parcel=parcel, status=new_status, updated_by=request.user)
    except Exception:
        if proof:  # the database change was rolled back, so do not leave the file behind
            proof.photo.storage.delete(proof.photo.name)
        raise

    log.info(
        "PARCEL_STATUS tracking=%s status=%s rider=%s ip=%s",
        parcel.tracking_number, new_status, request.user.username, ip(request),
    )
    if photo:
        log.info(
            "PROOF_UPLOAD tracking=%s status=%s rider=%s ip=%s",
            parcel.tracking_number, new_status, request.user.username, ip(request),
        )
    return True


@role_required("rider")
@require_POST
def update_delivery_status(request, parcel_id):
    """Rider starts a delivery or marks it failed (a photo of the failed attempt is optional).
    Delivered is not accepted here: it needs a photo and goes through upload_delivery_proof."""
    form = StatusUpdateForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Invalid status value.")
        return redirect("rider_dashboard")
    new_status = form.cleaned_data["status"]

    photo = None
    if new_status == "Failed" and request.FILES.get("photo"):
        photo_form = ProofOfDeliveryForm(request.POST, request.FILES)
        if not photo_form.is_valid():
            messages.error(request, "Invalid photo. Upload a JPG or PNG under 5 MB.")
            return redirect("rider_dashboard")
        photo = photo_form.cleaned_data["photo"]

    try:
        changed = _change_status(request, parcel_id, new_status, photo)
    except Http404:
        raise
    except Exception:
        error_log.exception("Delivery status update failed for parcel id %s", parcel_id)
        messages.error(request, "Update failed. Please try again.")
        return redirect("rider_dashboard")

    if changed:
        messages.success(request, "Delivery status updated successfully!")
    else:
        messages.error(request, "Invalid delivery status update.")
    return redirect("rider_dashboard")


@role_required("rider")
@require_POST
def upload_delivery_proof(request, parcel_id):
    """Rider uploads proof-of-delivery photo; sets parcel to Delivered."""
    form = ProofOfDeliveryForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "Invalid photo. Upload a JPG or PNG under 5 MB.")
        return redirect("rider_dashboard")

    try:
        changed = _change_status(request, parcel_id, "Delivered", form.cleaned_data["photo"])
    except Http404:
        raise
    except Exception:
        error_log.exception("Proof of delivery upload failed for parcel id %s", parcel_id)
        messages.error(request, "Upload failed. Please try again.")
        return redirect("rider_dashboard")

    if changed:
        messages.success(request, "Photo uploaded and parcel marked as Delivered!")
    else:
        messages.error(request, "Parcel must be Out for Delivery.")
    return redirect("rider_dashboard")


# ===========================================================================
# PROOF-OF-DELIVERY DOWNLOAD (authenticated & authorized)
# ===========================================================================

def serve_proof(request, parcel_id):
    """Serve proof photo only to authorized users (admin, assigned rider, owning seller)."""
    if not request.user.is_authenticated:
        raise PermissionDenied

    parcel = get_object_or_404(Parcel, pk=parcel_id)

    is_admin = request.user.role == User.Role.ADMIN
    is_rider = request.user == parcel.assigned_rider
    is_seller = request.user == parcel.seller

    if not (is_admin or is_rider or is_seller):
        raise PermissionDenied

    proof = get_object_or_404(ProofOfDelivery, parcel=parcel)
    ext = Path(proof.photo.name).suffix.lower()
    content_type = "image/png" if ext == ".png" else "image/jpeg"
    try:
        handle = proof.photo.storage.open(proof.photo.name, "rb")
    except (FileNotFoundError, OSError):
        log.error("PROOF_FILE_MISSING tracking=%s", parcel.tracking_number)
        raise Http404
    response = FileResponse(handle, content_type=content_type)
    response["Cache-Control"] = "private, no-store"
    response["Content-Disposition"] = "inline"
    return response
