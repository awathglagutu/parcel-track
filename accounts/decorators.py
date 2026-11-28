from functools import wraps
from django.core.exceptions import PermissionDenied

def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                from django.contrib.auth.views import redirect_to_login
                return redirect_to_login(request.get_full_path())
            if not request.user.is_active or request.user.role not in roles:
                raise PermissionDenied          # 403
            return view(request, *args, **kwargs)
        return wrapper
    return decorator
