import hashlib
import secrets
from datetime import timedelta
from contextlib import nullcontext

from django.db import transaction

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from accounts.email_codes import verify_email
from accounts.models import User, ADMIN_TOKEN_LIFETIME
from accounts.forms import CustomUserCreationForm
from landing_page.history import available, change
from landing_page.models import Project
from .checklist import SECTIONS
from .console_git import USAGE as GIT_USAGE
from .console import console_token, project_directories
from .testing import reports

# Create your views here.
def index(request):

    #if user is not logged in, redirect to home page
    if not request.user.is_authenticated:
        return redirect('accounts:login')

    return render(request, 'dashboard/index.html')

@never_cache
@sensitive_post_parameters('passkey', 'code')
@login_required
def admin_console(request):
    if not request.session.get('is_admin'):
        return redirect('accounts:admin_login')
    key = settings.CONSOLE_PASSKEY
    configured = bool(key.strip()) and not constant_time_compare(key, settings.ADMIN_PASSKEY or '')
    message = ''
    if not configured:
        message = 'Set CONSOLE_PASSKEY to a separate key before opening the console.'
    elif request.method == 'POST':
        if ('code' in request.POST or 'resend' in request.POST or
                constant_time_compare(request.POST.get('passkey', ''), key)):
            challenge = verify_email(request, 'console', key)
            if challenge is not None:
                return challenge
            return render_console(request)
        message = 'Incorrect console passkey.'
    return render(request, 'dashboard/console_login.html', {
        'configured': configured, 'message': message,
    })


def render_console(request):
    sections = [{'key': key, 'title': title, 'count': len(rows)}
                for key, (title, rows) in SECTIONS.items()]
    return render(request, 'dashboard/console.html', {
        'version': 76, 'sections': sections, 'console_token': console_token(request),
        'projects': list(project_directories()), 'git_usage': GIT_USAGE,
    })


@login_required
def admin_index(request):

    #only users who passed the admin passkey check can view this
    if not request.session.get('is_admin'):
        return redirect('accounts:admin_login')

    if request.method == 'POST':
        form = CustomUserCreationForm(request.POST)
        if form.is_valid():
            with change(request.user, 'admin', form.instance, 'account creation'):
                form.save()
            return redirect('dashboard:admin')
    else:
        form = CustomUserCreationForm()

    return render(request, 'dashboard/admin.html', {
        'users': User.objects.filter(delete_after__isnull=True).order_by('username'),
        'form': form,
        'testing_sections': SECTIONS,
        'testing_reports': reports(),
        'pending_projects': Project.objects.filter(is_approved=False).prefetch_related('images', 'members'),
    })

@login_required
def admin_delete_user(request, user_id):

    #only users who passed the admin passkey check can do this
    if not request.session.get('is_admin'):
        return redirect('accounts:admin_login')

    if request.method == 'POST':
        user_to_delete = get_object_or_404(User, pk=user_id, delete_after__isnull=True)

        #prevent the logged in admin from deleting their own account
        if user_to_delete.pk != request.user.pk:
            with change(request.user, 'admin', user_to_delete, 'account deletion'):
                user_to_delete.archive(timezone.now() + timedelta(days=1))

    return redirect('dashboard:admin')


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


@login_required
def request_admin_role(request, user_id):

    #only users who passed the admin passkey check can do this
    if not request.session.get('is_admin'):
        return redirect('accounts:admin_login')

    if request.method == 'POST':
        target = get_object_or_404(User, pk=user_id, delete_after__isnull=True)

        if target.pk == request.user.pk:
            messages.error(request, "You can't change your own role.")
        elif target.role == 'admin':
            messages.info(request, f'{target.username} is already an admin.')
        else:
            return send_admin_confirmation(request, target)

    return redirect('dashboard:admin')


def send_admin_confirmation(request, target, change_id=None):
    if not target.email:
        messages.error(request, 'This account needs an email address before becoming an admin.')
        return redirect('dashboard:admin')
    if not request.user.email:
        messages.error(request, 'Your account has no email address for confirmation.')
        return redirect('dashboard:admin')
    #random secret that goes in the emailed link; only its hash is saved
    token = secrets.token_urlsafe(32)
    link = request.build_absolute_uri(reverse('dashboard:confirm_admin', args=[token]))
    hours = int(ADMIN_TOKEN_LIFETIME.total_seconds() // 3600)
    try:
        sent = send_mail(
            subject=f'Confirm making {target.username} an admin',
            message=(
                f"Hi {request.user.username},\n\n"
                f"You asked to make {target.username} an admin on SwampWorks.\n\n"
                f"To confirm, open this link:\n{link}\n\n"
                f"The link works once and expires in {hours} hours. "
                f"If you didn't make this request, ignore this email and nothing will change."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[request.user.email],
            fail_silently=False,
        )
        if not sent:
            raise OSError('No confirmation sent')
    except Exception:
        messages.error(request, 'The confirmation email could not be sent. Check the email settings and try again.')
    else:
        target.admin_token_hash = _hash_token(token)
        target.admin_token_created = timezone.now()
        target.admin_requested_by = request.user
        target.admin_change_id = change_id
        target.save(update_fields=['admin_token_hash', 'admin_token_created',
                                   'admin_requested_by', 'admin_change_id'])
        messages.success(
            request,
            f'Confirmation email sent to {request.user.email}. After approval, {target.username} must also verify their email.',
        )

    return redirect('dashboard:admin')


@login_required
def make_regular_user(request, user_id):

    #only users who passed the admin passkey check can do this
    if not request.session.get('is_admin'):
        return redirect('accounts:admin_login')

    if request.method == 'POST':
        target = get_object_or_404(User, pk=user_id, delete_after__isnull=True)

        if target.pk == request.user.pk:
            messages.error(request, "You can't change your own role.")
        else:
            with change(request.user, 'admin', target, 'role change'):
                target.role = 'user'
                clear_confirmation(target)
            messages.success(request, f'{target.username} is now a regular user.')

    return redirect('dashboard:admin')


def clear_confirmation(target):
    target.admin_token_hash = ''
    target.admin_token_created = None
    target.admin_requested_by = None
    target.admin_change_id = None
    target.save(update_fields=['role', 'admin_token_hash', 'admin_token_created',
                               'admin_requested_by', 'admin_change_id'])


@never_cache
@transaction.atomic
def confirm_admin(request, token):
    accepting = token.startswith('accept-')
    if accepting and not request.user.is_authenticated:
        return render(request, 'dashboard/confirm_admin.html', {'login_needed': True})
    token_hash = _hash_token(token + ':' + request.user.email) if accepting else _hash_token(token)
    target = User.objects.select_for_update().filter(admin_token_hash=token_hash, is_active=True).first()
    if accepting and target and target.pk != request.user.pk:
        target = None
    actor = target.admin_requested_by if target else None
    valid = bool(target and target.admin_confirmation_pending and actor and
                 actor.is_active and actor.role == 'admin' and target.role == 'user')
    entry = None
    if valid:
        # Attribute the change to the requesting admin even if the email opens elsewhere.
        if target.admin_change_id:
            for action in ('undo', 'redo'):
                candidate = available(actor, 'admin', action)
                if (candidate and candidate.pk == target.admin_change_id
                        and candidate.model == 'user' and candidate.object_id == target.pk):
                    entry = candidate
                    break
            valid = entry is not None

    if request.method == 'POST' and valid:
        if not accepting:
            invitation = 'accept-' + secrets.token_urlsafe(32)
            link = request.build_absolute_uri(reverse('dashboard:confirm_admin', args=[invitation]))
            try:
                sent = send_mail(
                    'SwampWorks | Confirm your admin role',
                    f'{actor.username} approved admin access for {target.username}.\n'
                    'Sign in to that account, then open this link and confirm within 48 hours:\n'
                    f'{link}\n\nIf you did not expect this, ignore this message.',
                    settings.DEFAULT_FROM_EMAIL, [target.email], fail_silently=False,
                )
            except Exception:
                sent = 0
            if not sent:
                return render(request, 'dashboard/confirm_admin.html', {'delivery_failed': True})
            target.admin_token_hash = _hash_token(invitation + ':' + target.email)
            target.admin_token_created = timezone.now()
            target.save(update_fields=['admin_token_hash', 'admin_token_created'])
            return render(request, 'dashboard/confirm_admin.html', {'invited': True, 'target': target})
        with nullcontext() if entry else change(actor, 'admin', target, 'role change'):
            target.role = 'admin'
            clear_confirmation(target)
            if entry:
                entry.undone = not entry.undone
                entry.save(update_fields=['undone'])
        return render(request, 'dashboard/confirm_admin.html', {'confirmed': True, 'target': target})

    return render(request, 'dashboard/confirm_admin.html', {'valid': valid, 'accepting': accepting, 'target': target if valid else None})
