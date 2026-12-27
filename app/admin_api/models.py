from core.models import BaseAbstractModel, BaseAbstractModelQuerySet
from django.db import models


class RuntimeSettingChangeQuerySet(BaseAbstractModelQuerySet):
    def latest_by_key(self) -> dict[str, "RuntimeSettingChange"]:
        changes = self.select_related("created_by").order_by("key", "-created_at").distinct("key")
        return {change.key: change for change in changes}


class RuntimeSettingChange(BaseAbstractModel):
    """constance 는 값만 저장해 누가 언제 바꿨는지 남지 않는다."""

    key = models.CharField(max_length=128, db_index=True)
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)

    objects: RuntimeSettingChangeQuerySet = RuntimeSettingChangeQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.key}: {self.before!r} → {self.after!r}"
