import logging
import secrets
from pathlib import Path

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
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
)
from .models import DeliveryHistory, Parcel, ProofOfDelivery

log = logging.getLogger("security")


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


@role_required("seller")
def my_parcels(request):
    """Seller views and searches their own parcels (IDOR-safe)."""
    parcels = Parcel.objects.filter(seller=request.user).order_by("-created_at")
    search_query = request.GET.get("search", "").strip()
    if search_query:
        parcels = parcels.filter(
            Q(tracking_number__icontains=search_query)
            | Q(recipient_name__icontains=search_query)
        )
    return render(
        request,
        "delivery/my_parcels.html",
        {"parcels": parcels, "search_query": search_query},
    )


# ===========================================================================
# PUBLIC TRACKING  (No login required)
# ===========================================================================

def public_track(request):
    """Public tracking search form (also supports ?tracking_number= fallback)."""
    tracking_number = request.GET.get("tracking_number", "").strip()
    if tracking_number:
        return public_track_result(request, tracking_number)
    return render(request, "delivery/track.html")


def public_track_result(request, tracking_number):
    """Public tracking result — shows ONLY status history, never PII."""
    parcel = Parcel.objects.filter(tracking_number=tracking_number).first()
    if not parcel:
        return render(
            request,
            "delivery/track.html",
            {"error": "Tracking number not found."},
        )

    history = parcel.history.order_by("updated_at").values_list(
        "status", "updated_at"
    )
    return render(
        request,
        "delivery/track.html",
        {
            "tracking_number": parcel.tracking_number,
            "current_status": parcel.status,
            "history": history,
        },
    )


# ===========================================================================
# ADMIN VIEWS  (Module 3 — Admin Dashboard & Assignment)
# ===========================================================================

@role_required("admin")
def admin_dashboard(request):
    """Admin dashboard with parcel counts and listing."""
    search_query = request.GET.get("search", "").strip()
    parcels = Parcel.objects.select_related("seller", "assigned_rider").order_by(
        "-created_at"
    )
    if search_query:
        parcels = parcels.filter(
            Q(tracking_number__icontains=search_query)
            | Q(recipient_name__icontains=search_query)
        )

    # Summary counts
    counts = Parcel.objects.aggregate(
        registered=Count("pk", filter=Q(status="Registered")),
        assigned=Count("pk", filter=Q(status="Assigned")),
        out_for_delivery=Count("pk", filter=Q(status="Out for Delivery")),
        delivered=Count("pk", filter=Q(status="Delivered")),
        failed=Count("pk", filter=Q(status="Failed")),
    )

    riders = User.objects.filter(role=User.Role.RIDER, is_active=True).order_by(
        "username"
    )

    return render(
        request,
        "delivery/admin_dashboard.html",
        {
            "parcels": parcels,
            "counts": counts,
            "riders": riders,
            "search_query": search_query,
            "assign_form": AssignRiderForm(),
        },
    )


@role_required("admin")
@require_POST
def assign_rider(request, parcel_id):
    """Admin assigns a rider to a parcel."""
    parcel = get_object_or_404(Parcel, pk=parcel_id)
    form = AssignRiderForm(request.POST)
    if form.is_valid():
        rider = form.cleaned_data["rider"]
        with transaction.atomic():
            parcel.assigned_rider = rider
            parcel.status = "Assigned"
            parcel.save(update_fields=["assigned_rider", "status"])

            DeliveryHistory.objects.create(
                parcel=parcel,
                status="Assigned",
                updated_by=request.user,
            )
        log.info(
            "PARCEL_ASSIGN tracking=%s rider=%s admin=%s ip=%s",
            parcel.tracking_number,
            rider.username,
            request.user.username,
            ip(request),
        )
        messages.success(
            request,
            f"Parcel {parcel.tracking_number} assigned to rider {rider.username}.",
        )
    else:
        messages.error(request, "Invalid rider selection.")
    return redirect("admin_dashboard")


# ===========================================================================
# RIDER VIEWS  (Module 3 — Delivery Updates)
# ===========================================================================

@role_required("rider")
def rider_dashboard(request):
    """Rider views only their assigned parcels."""
    parcels = Parcel.objects.filter(assigned_rider=request.user).order_by("-created_at")
    context = {
        "parcels": parcels,
        "assigned_count": parcels.filter(status="Assigned").count(),
        "out_count": parcels.filter(status="Out for Delivery").count(),
        "delivered_count": parcels.filter(status="Delivered").count(),
        "failed_count": parcels.filter(status="Failed").count(),
    }
    return render(request, "delivery/rider_dashboard.html", context)


@role_required("rider")
@require_POST
def update_delivery_status(request, parcel_id):
    """Rider updates delivery status with valid-transition enforcement."""
    allowed_transitions = {
        "Assigned": ["Out for Delivery"],
        "Out for Delivery": ["Failed"],
    }

    form = StatusUpdateForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Invalid status value.")
        return redirect("rider_dashboard")

    new_status = form.cleaned_data["status"]

    with transaction.atomic():
        parcel = get_object_or_404(
            Parcel.objects.select_for_update(),
            pk=parcel_id,
            assigned_rider=request.user,
        )

        allowed = allowed_transitions.get(parcel.status, [])
        if new_status not in allowed:
            messages.error(request, "Invalid delivery status update.")
            return redirect("rider_dashboard")

        parcel.status = new_status
        parcel.save(update_fields=["status"])

        DeliveryHistory.objects.create(
            parcel=parcel,
            status=new_status,
            updated_by=request.user,
        )

    log.info(
        "PARCEL_STATUS tracking=%s status=%s rider=%s ip=%s",
        parcel.tracking_number,
        new_status,
        request.user.username,
        ip(request),
    )
    messages.success(request, "Delivery status updated successfully!")
    return redirect("rider_dashboard")


@role_required("rider")
@require_POST
def upload_delivery_proof(request, parcel_id):
    """Rider uploads proof-of-delivery photo; sets parcel to Delivered."""
    form = ProofOfDeliveryForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "Invalid photo. Upload a JPG or PNG under 5 MB.")
        return redirect("rider_dashboard")

    saved_file_name = None
    saved_storage = None

    try:
        with transaction.atomic():
            parcel = get_object_or_404(
                Parcel.objects.select_for_update(),
                pk=parcel_id,
                assigned_rider=request.user,
            )

            if parcel.status != "Out for Delivery":
                messages.error(request, "Parcel must be Out for Delivery.")
                return redirect("rider_dashboard")

            if ProofOfDelivery.objects.filter(parcel=parcel).exists():
                messages.error(request, "Proof of delivery already exists.")
                return redirect("rider_dashboard")

            proof = ProofOfDelivery(
                parcel=parcel,
                uploaded_by=request.user,
            )
            proof.photo = form.cleaned_data["photo"]
            proof.photo.save(proof.photo.name, proof.photo.file, save=False)

            saved_file_name = proof.photo.name
            saved_storage = proof.photo.storage

            proof.save()

            parcel.status = "Delivered"
            parcel.save(update_fields=["status"])

            DeliveryHistory.objects.create(
                parcel=parcel,
                status="Delivered",
                updated_by=request.user,
            )

    except (Http404, PermissionDenied):
        raise
    except Exception:
        if saved_file_name and saved_storage:
            try:
                saved_storage.delete(saved_file_name)
            except Exception:
                log.exception("Failed to clean up proof file")
        log.exception("Proof of delivery upload failed")
        messages.error(request, "Upload failed. Please try again.")
        return redirect("rider_dashboard")

    log.info(
        "PROOF_UPLOAD tracking=%s rider=%s ip=%s",
        parcel.tracking_number,
        request.user.username,
        ip(request),
    )
    messages.success(request, "Photo uploaded and parcel marked as Delivered!")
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
    file_path = proof.photo.storage.path(proof.photo.name)
    ext = Path(proof.photo.name).suffix.lower()
    content_type = "image/png" if ext == ".png" else "image/jpeg"
    return FileResponse(open(file_path, "rb"), content_type=content_type)
