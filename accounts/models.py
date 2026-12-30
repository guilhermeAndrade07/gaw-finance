import hashlib
import secrets

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class Account(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='account')
    name = models.CharField(max_length=150, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class InviteQuerySet(models.QuerySet):
    def pending(self):
        return self.filter(used_at=None, cancelled_at=None, expires_at__gt=timezone.now())


class Invite(models.Model):
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    is_superuser = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_invites',
    )
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = InviteQuerySet.as_manager()

    class Meta:
        ordering = ['-created_at']

    @staticmethod
    def generate_token():
        return secrets.token_urlsafe(32)

    @staticmethod
    def hash_token(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @property
    def is_used(self):
        return self.used_at is not None

    @property
    def is_expired(self):
        return timezone.now() > self.expires_at

    @property
    def is_valid(self):
        return self.status == 'pending'

    @property
    def status(self):
        if self.is_used:
            return 'used'
        if self.cancelled_at is not None:
            return 'cancelled'
        return 'expired' if self.is_expired else 'pending'

    def __str__(self):
        return f'{self.email} - {self.created_at}'


class MFASetup(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='mfa_setup',
    )
    secret = models.CharField(max_length=32, unique=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['user__username']

    def __str__(self):
        return f'MFA - {self.user.username}'


class RecoveryCode(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='recovery_codes',
    )
    code_hash = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'code_hash'],
                name='unique_recovery_code_per_user',
            ),
        ]

    @staticmethod
    def generate_code():
        return secrets.token_hex(5).upper()

    @staticmethod
    def hash_code(code):
        normalized = ''.join(code.split()).upper()
        return hashlib.sha256(normalized.encode()).hexdigest()

    @property
    def is_used(self):
        return self.used_at is not None

    def __str__(self):
        return f'Recovery code - {self.user.username}'
