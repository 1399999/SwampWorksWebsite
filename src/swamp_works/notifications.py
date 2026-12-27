"""SwampWorks notification messages and delivery policy."""
from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

from .constants import ADMIN_TOKEN_LIFETIME, CODE_LIFETIME


def deliver(recipient, subject, message):
    """Return delivery success so callers can withhold unsent challenges."""
    try:
        return bool(send_mail(subject, message, settings.DEFAULT_FROM_EMAIL,
                              [recipient], fail_silently=False))
    except Exception:
        return False


def send_code(user, title, code):
    minutes = int(CODE_LIFETIME.total_seconds() // 60)
    return deliver(
        user.email, f'SwampWorks | {title} verification',
        f'Your {title.lower()} code is {code}. It expires in {minutes} minutes.\n\n'
        'Enter it only on SwampWorks. Never share this code. If you did not request it, ignore this email.',
    )


def send_admin_link(request, target, token, *, approved_by=None):
    link = request.build_absolute_uri(reverse('dashboard:confirm_admin', args=[token]))
    hours = int(ADMIN_TOKEN_LIFETIME.total_seconds() // 3600)
    if approved_by is not None:
        return deliver(
            target.email, 'SwampWorks | Confirm your admin role',
            f'{approved_by.username} approved admin access for {target.username}.\n'
            f'Sign in to that account, then open this link and confirm within {hours} hours:\n'
            f'{link}\n\nIf you did not expect this, ignore this message.',
        )
    return deliver(
        request.user.email, f'Confirm making {target.username} an admin',
        f"Hi {request.user.username},\n\n"
        f"You asked to make {target.username} an admin on SwampWorks.\n\n"
        f"To confirm, open this link:\n{link}\n\n"
        f"The link works once and expires in {hours} hours. "
        f"If you didn't make this request, ignore this email and nothing will change.",
    )


def notify_project(request, project):
    if not settings.ADMIN_EMAIL:
        return

    review_url = request.build_absolute_uri(reverse('dashboard:admin'))
    deliver(settings.ADMIN_EMAIL,
        subject='New project submitted for approval',
        message=(
            f"A new project was submitted and is waiting for approval.\n\n"
            f"Title: {project.title}\n"
            f"Description: {project.description}\n\n"
            f"Review, edit and approve it here: {review_url}"
        ),
    )


def notify_idea(request, idea):
    if not settings.ADMIN_EMAIL:
        return

    ideas_url = request.build_absolute_uri(reverse('landing_page:ideas'))
    deliver(settings.ADMIN_EMAIL,
        subject='New project IDEA posted',
        message=(
            f"A new project idea was posted on the Project Ideas page.\n\n"
            f"Idea: {idea.description}\n\n"
            f"View all ideas here: {ideas_url}"
        ),
    )
