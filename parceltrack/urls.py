"""
URL configuration for parceltrack project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
"""
from django.contrib import admin
from django.urls import include, path

from accounts import views as account_views

urlpatterns = [
    path('', account_views.root_redirect, name='root'),
    path('admin/', admin.site.urls),
    path('accounts/register/', account_views.register, name='register'),
    path('accounts/login/', account_views.login_view, name='login'),
    path('accounts/logout/', account_views.logout_view, name='logout'),
    path('accounts/password/change/', account_views.change_password, name='change_password'),
    path('seller/', account_views.seller_home, name='seller_home'),
    path('rider/', account_views.rider_home, name='rider_home'),
    path('admin-home/', account_views.admin_home, name='admin_home'),
    path('admin-home/riders/create/', account_views.create_rider, name='create_rider'),
    path('admin-home/riders/<int:rider_id>/toggle/', account_views.toggle_rider_active, name='toggle_rider_active'),
    # Delivery app (parcels, tracking, rider dashboard, admin dashboard)
    path('', include('delivery.urls')),
]

handler403 = 'accounts.views.permission_denied_view'
handler404 = 'accounts.views.not_found_view'
handler500 = 'accounts.views.server_error_view'
