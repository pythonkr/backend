from collections.abc import Generator
from contextlib import contextmanager

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.db import transaction
from django.db.models import QuerySet
from user.models import UserExt


def _email_state(user: UserExt) -> tuple[tuple[int, str] | None, set[str]]:
    addresses = list(EmailAddress.objects.filter(user=user).values_list("id", "email", "primary"))
    primary = next(((pk, email) for pk, email, is_primary in addresses if is_primary), None)
    return primary, {email.lower() for _, email, _ in addresses}


@contextmanager
def keep_user_email_in_sync(user: UserExt) -> Generator[None]:
    """대표 이메일이 바뀔 때만 User.email 을 맞춘다 — 같은 요청에서 운영자가 직접 고친 값을 덮어쓰지 않도록."""
    with transaction.atomic():
        primary_before, emails_before = _email_state(user)
        yield
        primary_after, emails_after = _email_state(user)
        if primary_after and primary_after != primary_before:
            email = primary_after[1]
        elif (removed := emails_before - emails_after) and _current_email(user) in removed:
            fallback = EmailAddress.objects.filter(user=user).order_by("-primary", "-verified", "pk").first()
            email = fallback.email if fallback else ""
        else:
            return
        UserExt.objects.filter(pk=user.pk).update(email=email)
        user.email = email


def _current_email(user: UserExt) -> str:
    user.refresh_from_db(fields=["email"])
    return user.email.lower()


def delete_social_accounts_and_cleanup_user_emails(social_accounts: QuerySet[SocialAccount]) -> None:
    with transaction.atomic():
        if not (affected_user_ids := set(social_accounts.values_list("user_id", flat=True))):
            return
        social_accounts.delete()
        EmailAddress.objects.filter(user_id__in=affected_user_ids).exclude(
            user_id__in=SocialAccount.objects.filter(user_id__in=affected_user_ids).values("user_id")
        ).delete()
