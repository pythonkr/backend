import collections.abc
import typing
import uuid

from core.const.regex import COLOR_REGEX
from core.util.thread_local import get_current_user
from django.contrib.auth import get_user_model
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Now
from django.utils import timezone

if typing.TYPE_CHECKING:
    from user.models import UserExt  # noqa: F401

User = get_user_model()


class BaseAbstractModelQuerySet(models.QuerySet):
    def create(self, **kwargs: dict) -> models.Model:
        current_user = get_current_user()
        return super().create(**(kwargs | {"created_by": current_user, "updated_by": current_user}))

    def bulk_create(self, objs: collections.abc.Iterable[models.Model], *args, **kwargs) -> list[models.Model]:
        # bulk_create는 save()/create()를 우회하므로 audit FK를 직접 채움.
        # create()/save()와 달리 호출자가 명시한 값은 보존(fill-if-missing) — 명시적 작성자 지정(예: NHN 동기화) 존중.
        objs = list(objs)
        current_user = get_current_user()
        for obj in objs:
            if obj.created_by_id is None:
                obj.created_by = current_user
            if obj.updated_by_id is None:
                obj.updated_by = current_user
        return super().bulk_create(objs, *args, **kwargs)

    def update(self, **kwargs: dict) -> int:
        if "updated_by" not in kwargs and "updated_by_id" not in kwargs:
            kwargs |= {"updated_by": get_current_user()}
        kwargs.setdefault("updated_at", timezone.now())
        return super().update(**kwargs)

    def delete(self) -> int:  # type: ignore[override]
        return super().update(deleted_by=get_current_user(), deleted_at=Now())

    def hard_delete(self) -> tuple[int, dict[str, int]]:
        return super().delete()

    def filter_active(self) -> typing.Self:
        return self.filter(deleted_at__isnull=True)

    def select_related_with_user(self, *fields) -> typing.Self:
        _fields = set(fields) | {"created_by", "updated_by", "deleted_by"}
        return self.select_related(*_fields)

    def get_choices_queryset(self) -> typing.Self:
        fields = set(self.model.choices_select_related)
        if self.model.choices_meta_schema:
            fields |= {"created_by", "updated_by"}  # audit 메타 출력을 위한 join
        return self.select_related(*fields) if fields else self.all()


class BaseAbstractModel(models.Model):
    choices_select_related: typing.ClassVar[tuple[str, ...]] = ()
    choices_meta_schema: typing.ClassVar[dict[str, dict[str, str]]] = {}

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey["UserExt", "UserExt"](
        User, on_delete=models.PROTECT, null=True, related_name="%(class)s_created_by"
    )
    updated_by = models.ForeignKey["UserExt", "UserExt"](
        User, on_delete=models.PROTECT, null=True, related_name="%(class)s_updated_by"
    )
    deleted_by = models.ForeignKey["UserExt", "UserExt"](
        User, on_delete=models.PROTECT, null=True, related_name="%(class)s_deleted_by"
    )

    objects: BaseAbstractModelQuerySet = BaseAbstractModelQuerySet.as_manager()  # type: ignore[misc, assignment]

    class Meta:
        abstract = True

    def get_choice_meta(self) -> dict:
        if not self.choices_meta_schema:
            return {}
        return self._choice_meta_fields() | self.get_audit_choice_meta()

    def _choice_meta_fields(self) -> dict:
        return {}

    def get_audit_choice_meta(self) -> dict:
        return {
            "created_by": self.created_by_id and str(self.created_by),
            "updated_by": self.updated_by_id and str(self.updated_by),
            "created_at": self.created_at and timezone.localtime(self.created_at).isoformat(),
            "updated_at": self.updated_at and timezone.localtime(self.updated_at).isoformat(),
        }

    def save(  # type: ignore[override]
        self,
        *,
        force_insert: bool = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: collections.abc.Iterable[str] | None = None,
    ) -> None:
        if update_fields:
            update_fields = set(update_fields) | {"updated_at", "updated_by"}
        current_user = get_current_user()
        self.updated_by = current_user
        if self._state.adding:
            self.created_by = current_user
        super().save(force_insert=force_insert, force_update=force_update, using=using, update_fields=update_fields)

    def delete(self, using: str | None = None) -> None:
        self.deleted_at = Now()
        self.deleted_by = get_current_user()
        super().save(using=using, update_fields={"deleted_by", "deleted_at"})


class MarkdownField(models.TextField):
    is_markdown = True


class ColorField(models.CharField):
    empty_strings_allowed = False
    default_validators: typing.ClassVar = [
        RegexValidator(regex=COLOR_REGEX, message="색상은 #RRGGBB 형식이어야 합니다.")
    ]

    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("max_length", 7)
        super().__init__(*args, **kwargs)

    def get_prep_value(self, value: str | None) -> str | None:
        return super().get_prep_value(value) or None
