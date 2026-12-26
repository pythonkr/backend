from core.models import BaseAbstractModel
from django.db import models


class GoogleOAuth2(BaseAbstractModel):
    refresh_token = models.CharField(max_length=512)
    email = models.EmailField(null=True, blank=True, help_text="토큰을 발급한 Google 계정 (토큰을 확인할 때 채움)")

    def __str__(self) -> str:
        return self.email or "Google 계정 (이메일 확인 전)"
