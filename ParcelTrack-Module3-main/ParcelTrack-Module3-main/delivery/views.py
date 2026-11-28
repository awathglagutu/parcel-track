
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from .models import Parcel, DeliveryHistory

from .forms import ProofOfDeliveryForm
from .models import ProofOfDelivery

import logging
logger = logging.getLogger(__name__)

class RiderLoginView(LoginView):
    template_name = "delivery/login.html"
    redirect_authenticated_user = False
    next_page = reverse_lazy("rider_dashboard")


@login_required
def rider_dashboard(request):
    # Check if the logged-in user is a Rider
    if not request.user.groups.filter(name="Rider").exists():
        return HttpResponseForbidden("Access denied.")

    # Get parcels assigned to this rider
    parcels = Parcel.objects.filter(
        assigned_rider=request.user
    ).order_by("-created_at")

    # Dashboard summary cards
    context = {
        "parcels": parcels,
        "assigned_count": parcels.filter(
            status="Assigned"
        ).count(),
        "out_count": parcels.filter(
            status="Out for Delivery"
        ).count(),
        "delivered_count": parcels.filter(
            status="Delivered"
        ).count(),
        "failed_count": parcels.filter(
            status="Failed"
        ).count(),
    }

    return render(
        request,
        "delivery/rider_dashboard.html",
        context
    )


@login_required
@require_POST
def update_delivery_status(request, parcel_id):
    # Only Riders can update deliveries
    if not request.user.groups.filter(name="Rider").exists():
        return HttpResponseForbidden("Access denied.")

    new_status = request.POST.get("status")

    allowed_transitions = {
        "Assigned": ["Out for Delivery"],
        "Out for Delivery": ["Failed"],
    }

    with transaction.atomic():
        # Rider can only update their assigned parcel
        parcel = get_object_or_404(
            Parcel.objects.select_for_update(),
            id=parcel_id,
            assigned_rider=request.user
        )

        allowed = allowed_transitions.get(
            parcel.status, []
        )

        if new_status not in allowed:
            messages.error(
                request,
                "Invalid delivery status update."
            )
            return redirect("rider_dashboard")

        # Save the new delivery status
        parcel.status = new_status
        parcel.save(update_fields=["status"])

        # Record the update in delivery history
        DeliveryHistory.objects.create(
            parcel=parcel,
            status=new_status,
            updated_by=request.user
        )

    messages.success(
        request,
        "Delivery status updated successfully!"
    )

    return redirect("rider_dashboard")



@login_required
@require_POST
def upload_delivery_proof(request, parcel_id):
    if not request.user.groups.filter(name="Rider").exists():
        return HttpResponseForbidden("Access denied.")

    form = ProofOfDeliveryForm(request.POST, request.FILES)

    if not form.is_valid():
        messages.error(
            request,
            "Invalid photo. Upload a JPG or PNG under 5 MB."
        )
        return redirect("rider_dashboard")

    saved_file_name = None
    saved_storage = None

    try:
        with transaction.atomic():
            parcel = get_object_or_404(
                Parcel.objects.select_for_update(),
                id=parcel_id,
                assigned_rider=request.user
            )

            if parcel.status != "Out for Delivery":
                messages.error(
                    request,
                    "Parcel must be Out for Delivery."
                )
                return redirect("rider_dashboard")

            if ProofOfDelivery.objects.filter(
                parcel=parcel
            ).exists():
                messages.error(
                    request,
                    "Proof of delivery already exists."
                )
                return redirect("rider_dashboard")

            proof = ProofOfDelivery(
                parcel=parcel,
                uploaded_by=request.user
            )

            proof.photo = form.cleaned_data["photo"]

            # Save file to private storage
            proof.photo.save(
                proof.photo.name,
                proof.photo.file,
                save=False
            )

            saved_file_name = proof.photo.name
            saved_storage = proof.photo.storage

            # Save database record
            proof.save()

            parcel.status = "Delivered"
            parcel.save(update_fields=["status"])

            DeliveryHistory.objects.create(
                parcel=parcel,
                status="Delivered",
                updated_by=request.user
            )

    except Exception:
        # Remove file if database transaction fails
        if saved_file_name and saved_storage:
            try:
                saved_storage.delete(saved_file_name)
            except Exception:
                logger.exception(
                    "Failed to clean up proof file"
                )

        logger.exception(
            "Proof of delivery upload failed"
        )

        messages.error(
            request,
            "Upload failed. Please try again."
        )
        return redirect("rider_dashboard")

    messages.success(
        request,
        "Photo uploaded and parcel marked as Delivered!"
    )
    return redirect("rider_dashboard")
