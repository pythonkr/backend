from typing import Any, ClassVar

from django.db.models import Model
from rest_framework import exceptions, viewsets


def in_use_error(usages: list[str]) -> exceptions.ValidationError:
    return exceptions.ValidationError(
        f"다른 곳에서 쓰고 있어 삭제할 수 없습니다: {', '.join(usages)}. 먼저 옮기거나 삭제해주세요."
    )


class RejectDestroyInUseMixin(viewsets.GenericViewSet):
    """soft delete 는 참조를 남겨 지워진 행을 가리키게 하므로, 쓰는 중이면 거절하고 쓰는 곳을 알린다."""

    # 역참조 accessor → 화면에 보일 이름, 또는 (이름, 그중 '쓰는 중'으로 셀 조건)
    in_use_relations: ClassVar[dict[str, str | tuple[str, dict[str, Any]]]]

    def perform_destroy(self, instance: Model) -> None:
        usages = []
        for accessor, spec in self.in_use_relations.items():
            label, lookups = (spec, {}) if isinstance(spec, str) else spec
            related = getattr(instance, accessor)
            related = related.filter_active() if hasattr(related, "filter_active") else related.all()
            if count := related.filter(**lookups).count():
                usages.append(f"{label} {count}건")
        if usages:
            raise in_use_error(usages)
        super().perform_destroy(instance)
