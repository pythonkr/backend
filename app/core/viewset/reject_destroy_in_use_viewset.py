from typing import ClassVar

from django.db.models import Model
from rest_framework import exceptions, viewsets


class RejectDestroyInUseMixin(viewsets.GenericViewSet):
    """다른 데이터가 아직 쓰고 있으면 삭제를 거절하고 어디서 쓰는지 알린다.

    soft delete 라 지워도 참조는 남고, 남은 참조가 지워진 행을 가리켜 다른 화면의 저장을 막는다.
    """

    # 역참조 accessor → 화면에 보일 이름
    in_use_relations: ClassVar[dict[str, str]]

    def perform_destroy(self, instance: Model) -> None:
        usages = []
        for accessor, label in self.in_use_relations.items():
            related = getattr(instance, accessor)
            if count := (related.filter_active() if hasattr(related, "filter_active") else related.all()).count():
                usages.append(f"{label} {count}건")
        if usages:
            raise exceptions.ValidationError(
                f"다른 곳에서 쓰고 있어 삭제할 수 없습니다: {', '.join(usages)}. 먼저 옮기거나 삭제해주세요."
            )
        super().perform_destroy(instance)
