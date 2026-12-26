from core.models import BaseAbstractModel
from django.db import models


class RuntimeSettingChange(BaseAbstractModel):
    """어드민에서 바꾼 런타임 설정(django-constance) 기록. constance 는 값만 저장해 누가 언제 바꿨는지 남지 않는다."""

    key = models.CharField(max_length=128, db_index=True)
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.key}: {self.before!r} → {self.after!r}"
