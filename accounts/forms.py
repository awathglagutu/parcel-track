from django.contrib.auth.forms import UserCreationForm

from accounts.decorators import role_required
from .models import User

class SellerRegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "email")      # NOTE: role is NOT a form field

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.SELLER        # forced server-side
        if commit:
            user.save()
        return user
# forms.py: same as the seller form, but role = RIDER
class RiderCreateForm(SellerRegisterForm):
    def save(self, commit=True):
        user = super(SellerRegisterForm, self).save(commit=False)
        user.role = User.Role.RIDER
        if commit:
            user.save()
        return user

# views.py
@role_required("admin")
def create_rider(request):
    form = RiderCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("admin_home")
    return render(request, "accounts/create_rider.html", {"form": form})