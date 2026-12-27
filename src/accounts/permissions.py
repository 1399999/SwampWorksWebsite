"""Authorization shared by HTML pages and JSON endpoints."""
from functools import wraps

from django.shortcuts import redirect


def is_admin(request):
    return request.user.is_authenticated and bool(request.session.get('is_admin'))


def can_manage_project(request, project):
    return is_admin(request) or (
        request.user.is_authenticated and project.members.filter(user=request.user).exists()
    )


def admin_required(denied='accounts:admin_login'):
    def decorate(view):
        @wraps(view)
        def checked(request, *args, **kwargs):
            if not is_admin(request):
                return redirect(denied)
            return view(request, *args, **kwargs)
        return checked
    return decorate
