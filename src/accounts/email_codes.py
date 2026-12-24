"""One-use email codes shared by the two passkey gates."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F
from django.shortcuts import render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import EmailChallenge, User


def digest(key, value):
    return salted_hmac(key, value, algorithm='sha256').hexdigest()


def verify_email(request, purpose, passkey):
    """Return a challenge response, or None only after consuming a valid code."""
    user = request.user
    title = 'Console access' if purpose == 'console' else 'Admin activation'
    binding = digest('email.binding', repr((user.pk, user.email, user.role, purpose,
                                            request.session.session_key, passkey)))

    def page(error='', restart=False):
        return render(request, 'accounts/email_code.html', {
            'title': title, 'error': error, 'restart': restart,
        })

    def code_hash(sent, code):
        return digest('email.code', f'{binding}:{sent.timestamp()}:{code}')

    try:
        validate_email(user.email)
    except ValidationError:
        return page('Your account needs a valid email address. Contact a site administrator.', True)

    now = timezone.now()
    with transaction.atomic():
        User.objects.select_for_update().get(pk=user.pk)
        records = EmailChallenge.objects.filter(user=user, purpose=purpose)
        current = records.select_for_update().first()
        active = bool(current and current.binding == binding and current.digest and
                      current.sent_at > now - timedelta(minutes=10) and current.attempts < 5)
        if 'code' in request.POST:
            if not active:
                return page('This code is no longer valid. Start again.', True)
            code = request.POST['code'].strip()
            attempt = records.filter(digest=current.digest, attempts__lt=5)
            if constant_time_compare(current.digest, code_hash(current.sent_at, code)):
                if attempt.update(digest=''):
                    return None
                return page('This code was already used. Start again.', True)
            attempt.update(attempts=F('attempts') + 1)
            if current.attempts >= 4:
                return page('Too many incorrect codes. Start again.', True)
            return page('Incorrect code. Try again.')
        if 'resend' in request.POST and not active:
            return page('Start again to request a new code.', True)
        if current and current.sent_at > now - timedelta(seconds=60):
            return page('Please wait one minute between code requests.', not active)
        code = f'{secrets.randbelow(1000000):06d}'
        try:
            sent = send_mail(
                f'SwampWorks | {title} verification',
                f'Your {title.lower()} code is {code}. It expires in 10 minutes.\n\n'
                'Enter it only on SwampWorks. Never share this code. If you did not request it, ignore this email.',
                settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False,
            )
        except Exception:
            sent = 0
        if not sent:
            return page('We could not send your code. Try again or contact a site administrator.', not active)
        EmailChallenge.objects.update_or_create(user=user, purpose=purpose, defaults={
            'binding': binding, 'digest': code_hash(now, code), 'sent_at': now, 'attempts': 0,
        })
    return page()
