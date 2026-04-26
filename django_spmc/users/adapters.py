from __future__ import annotations

import typing

from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils.html import strip_tags

if typing.TYPE_CHECKING:
    from allauth.socialaccount.models import SocialLogin
    from django.http import HttpRequest

    from django_spmc.users.models import User


class AccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request: HttpRequest) -> bool:
        return getattr(settings, "ACCOUNT_ALLOW_REGISTRATION", True)

    def save_user(self, request: HttpRequest, user: User, form, commit: bool = True) -> User:
        # Save user but force inactive until admin approval
        user = super().save_user(request, user, form, commit=False)
        user.is_active = False
        if commit:
            user.save()

        # Send custom pending approval email
        self.send_pending_approval_email(request, user)
        return user

    def send_pending_approval_email(self, request: HttpRequest, user: User) -> None:
        site_name = getattr(request, "site", None)
        site_name = site_name.name if site_name else getattr(settings, "SITE_NAME", "Our Platform")
        
        subject = f"Account Registration Pending Approval | {site_name}"
        context = {"user": user, "site_name": site_name}

        html_message = render_to_string("account/email/pending_approval.html", context)
        plain_message = strip_tags(html_message)

        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            html_message=html_message,
        )


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    def is_open_for_signup(
        self,
        request: HttpRequest,
        sociallogin: SocialLogin,
    ) -> bool:
        return getattr(settings, "ACCOUNT_ALLOW_REGISTRATION", True)

    def populate_user(
        self,
        request: HttpRequest,
        sociallogin: SocialLogin,
        data: dict[str, typing.Any],
    ) -> User:
        """
        Populates user information from social provider info.
        Auto-activates Keycloak users and preserves name population logic.
        """
        user = super().populate_user(request, sociallogin, data)
        
        # Auto-activate social (Keycloak) users
        user.is_active = True

        # Preserve your existing name population logic
        if not user.name:
            if name := data.get("name"):
                user.name = name
            elif first_name := data.get("first_name"):
                user.name = first_name
                if last_name := data.get("last_name"):
                    user.name += f" {last_name}"
        return user

    def pre_social_login(self, request: HttpRequest, sociallogin: SocialLogin) -> None:
        """
        If an existing local user (inactive) logs in via Keycloak,
        activate them automatically.
        """
        if sociallogin.is_existing:
            user = sociallogin.user
            if not user.is_active:
                user.is_active = True
                user.save()

    def is_auto_signup_allowed(self, request: HttpRequest, sociallogin: SocialLogin) -> bool:
        # Allow automatic account creation for social accounts
        return True