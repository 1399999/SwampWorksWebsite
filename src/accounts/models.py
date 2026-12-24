from datetime import timedelta

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

# how long an emailed "become an admin" link stays valid
ADMIN_TOKEN_LIFETIME = timedelta(hours=48)


class User(AbstractUser):
    ROLE_CHOICES = [
        ('user', 'User'),
        ('admin', 'Admin'),
    ]

    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='user')

    # Keep deleted accounts disabled for the undo window without copying credentials.
    delete_after = models.DateTimeField(null=True, blank=True, db_index=True)
    admin_requested_by = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
    )
    admin_change_id = models.PositiveBigIntegerField(null=True, blank=True)

    def archive(self, deadline):
        self.is_active = False
        self.delete_after = deadline
        self.admin_token_hash = ''
        self.admin_token_created = None
        self.admin_requested_by = None
        self.admin_change_id = None
        self.save(update_fields=['is_active', 'delete_after', 'admin_token_hash',
                                 'admin_token_created', 'admin_requested_by', 'admin_change_id'])

    # only a hash of the emailed secret is stored, never the secret itself
    admin_token_hash = models.CharField(max_length=64, blank=True)
    admin_token_created = models.DateTimeField(null=True, blank=True)

    @property
    def admin_confirmation_pending(self):
        return bool(
            self.admin_token_hash
            and self.admin_token_created
            and timezone.now() - self.admin_token_created < ADMIN_TOKEN_LIFETIME
        )


class EmailChallenge(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    purpose = models.CharField(max_length=12)
    binding = models.CharField(max_length=64)
    digest = models.CharField(max_length=64)
    sent_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'purpose'], name='one_email_challenge_per_purpose'),
        ]
