
from django.urls import path
from django.contrib.auth.views import LogoutView

from .views import (
    RiderLoginView,
    rider_dashboard,
    update_delivery_status,
    upload_delivery_proof,
)

urlpatterns = [
    path(
        "login/",
        RiderLoginView.as_view(),
        name="login"
    ),

    path(
        "logout/",
        LogoutView.as_view(),
        name="logout"
    ),

    path(
        "rider/",
        rider_dashboard,
        name="rider_dashboard"
    ),

    path(
        "rider/update/<int:parcel_id>/",
        update_delivery_status,
        name="update_delivery_status"
    ),

    path(
        "rider/upload/<int:parcel_id>/",
        upload_delivery_proof,
        name="upload_delivery_proof"
    ),
]
