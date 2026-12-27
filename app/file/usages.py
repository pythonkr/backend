from collections import defaultdict

from core.models import MarkdownField
from django.apps import apps
from django.db import models
from django.db.models.functions import Cast
from django.utils.encoding import filepath_to_uri
from file.models import PublicFile
from notification.models import EmailNotificationTemplate
from participant_portal_api.models import ModificationAudit
from shop.product.models import Product

USAGE_LABELS = {
    "user.UserExt": "사용자",
    "event.Event": "행사",
    "presentation.Presentation": "발표",
    "presentation.PresentationSpeaker": "발표자",
    "sponsor.Sponsor": "후원사",
    "product.Product": "상품",
    "cms.Section": "페이지 섹션",
    "notification.EmailNotificationTemplate": "메일 템플릿",
}
# MarkdownField 는 아니지만 이미지 주소를 붙여 넣는 칸.
_EXTRA_TEXT_FIELDS = {Product: ["description_ko", "description_en"], EmailNotificationTemplate: ["data"]}


def _fields_by_model() -> dict[type[models.Model], list[str]]:
    # related_name="+" 인 FK(행사 로고 등)까지 보려고 숨은 관계를 포함한다.
    fields = defaultdict(list)
    for rel in PublicFile._meta.get_fields(include_hidden=True):
        if rel.auto_created and not rel.concrete and not rel.related_model._meta.object_name.startswith("Historical"):
            fields[rel.related_model].append(rel.field.name)
    return fields


def find_public_file_usages(file: PublicFile) -> list[str]:
    in_use = []
    for model, field_names in _fields_by_model().items():
        q = models.Q()
        for name in field_names:
            q |= models.Q(**{name: file})
        referrers = model._base_manager.filter(q)
        if hasattr(model, "deleted_at"):
            referrers = referrers.filter(deleted_at__isnull=True)
        if count := referrers.count():
            in_use.append(f"{USAGE_LABELS.get(model._meta.label, model._meta.verbose_name)} {count}건")

    # FK 없이 id·주소로만 가리키는 곳.
    pending = (
        ModificationAudit.objects.filter_active()
        .filter(status=ModificationAudit.Status.REQUESTED)
        .annotate(data_text=Cast("modification_data", models.TextField()))
        .filter(data_text__contains=str(file.pk))
    )
    if count := pending.count():
        in_use.append(f"승인 전 수정 요청 {count}건")

    # 본문에는 file.url 이 들어가 한글·공백이 퍼센트 인코딩돼 있을 수 있다.
    names = {file.file.name, filepath_to_uri(file.file.name)}
    for model, field_names in _text_fields_by_model().items():
        q = models.Q()
        for field in field_names:
            for name in names:
                q |= models.Q(**{f"{field}__contains": name})
        if count := model.objects.filter_active().filter(q).count():
            in_use.append(f"{USAGE_LABELS.get(model._meta.label, model._meta.verbose_name)} 본문에 붙인 주소 {count}건")
    return in_use


def _text_fields_by_model() -> dict[type[models.Model], list[str]]:
    fields = defaultdict(list, {model: list(names) for model, names in _EXTRA_TEXT_FIELDS.items()})
    for model in apps.get_models():
        if model._meta.object_name.startswith("Historical"):
            continue
        fields[model] += [f.name for f in model._meta.concrete_fields if isinstance(f, MarkdownField)]
    return {model: names for model, names in fields.items() if names}
