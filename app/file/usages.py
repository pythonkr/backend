import dataclasses
from collections import defaultdict

from cms.models import Section
from django.db import models
from django.db.models.functions import Cast
from file.models import PublicFile
from participant_portal_api.models import ModificationAudit

USAGE_LABELS = {
    "user.UserExt": "사용자",
    "event.Event": "행사",
    "presentation.Presentation": "발표",
    "presentation.PresentationSpeaker": "발표자",
    "sponsor.Sponsor": "후원사",
    "product.Product": "상품",
}


@dataclasses.dataclass
class PublicFileUsages:
    in_use: list[str]
    referenced_by_deleted: bool


def _fields_by_model() -> dict[type[models.Model], list[str]]:
    # related_name="+" 인 FK(행사 로고 등)까지 보려고 숨은 관계를 포함한다.
    fields = defaultdict(list)
    for rel in PublicFile._meta.get_fields(include_hidden=True):
        if rel.auto_created and not rel.concrete and not rel.related_model._meta.object_name.startswith("Historical"):
            fields[rel.related_model].append(rel.field.name)
    return fields


def find_public_file_usages(file: PublicFile) -> PublicFileUsages:
    in_use, referenced_by_deleted = [], False
    for model, field_names in _fields_by_model().items():
        q = models.Q()
        for name in field_names:
            q |= models.Q(**{name: file})
        referrers = model._base_manager.filter(q)
        if hasattr(model, "deleted_at"):
            referenced_by_deleted |= referrers.filter(deleted_at__isnull=False).exists()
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
    sections = Section.objects.filter_active().filter(
        models.Q(body_ko__contains=file.file.name) | models.Q(body_en__contains=file.file.name),
        page__deleted_at__isnull=True,
    )
    for label, qs in (("승인 전 수정 요청", pending), ("페이지 섹션 본문", sections)):
        if count := qs.count():
            in_use.append(f"{label} {count}건")
    return PublicFileUsages(in_use=in_use, referenced_by_deleted=referenced_by_deleted)
