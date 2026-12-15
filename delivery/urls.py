from django.urls import path
from . import views

urlpatterns = [
    # Seller: register parcel & view own parcels
    path("seller/parcels/register/", views.register_parcel, name="register_parcel"),
    path("seller/parcels/", views.my_parcels, name="my_parcels"),

    # Parcel detail (seller own / rider assigned / admin all)
    path("parcels/<int:parcel_id>/", views.parcel_detail, name="parcel_detail"),

    # Public tracking (no login required)
    path("track/", views.public_track, name="public_track"),
    path("track/<str:tracking_number>/", views.public_track_result, name="public_track_result"),

    # Admin dashboard & assignment
    path("admin-dashboard/", views.admin_dashboard, name="admin_dashboard"),
    path("admin-dashboard/assign/<int:parcel_id>/", views.assign_rider, name="assign_rider"),

    # Rider dashboard & delivery updates
    path("rider/dashboard/", views.rider_dashboard, name="rider_dashboard"),
    path("rider/update/<int:parcel_id>/", views.update_delivery_status, name="update_delivery_status"),
    path("rider/upload/<int:parcel_id>/", views.upload_delivery_proof, name="upload_delivery_proof"),

    # Proof-of-delivery download (authenticated)
    path("proof/<int:parcel_id>/", views.serve_proof, name="serve_proof"),
]
