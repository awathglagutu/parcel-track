# accounts/views.py
from django.shortcuts import render, redirect
from .forms import SellerRegisterForm

def register(request):
    form = SellerRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("login")
    return render(request, "accounts/register.html", {"form": form})

from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.views.decorators.http import require_POST

ROLE_HOME = {"seller": "seller_home", "rider": "rider_home", "admin": "admin_home"}

def login_view(request):
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)                 # verifies hash earlier, cycles session key here
        return redirect(ROLE_HOME[user.role])
    return render(request, "accounts/login.html", {"form": form})

@require_POST
def logout_view(request):
    logout(request)                          # flushes the session
    return redirect("login")