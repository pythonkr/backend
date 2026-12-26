from admin_api.filtersets.modification_audit import ModificationAuditAdminFilterSet
from admin_api.serializers.modification_audit import (
    ModificationAuditApprovalAdminSerializer,
    ModificationAuditRejectionAdminSerializer,
    ModificationAuditResponseAdminSerializer,
    PresentationModificationAuditPreviewAdminSerializer,
    UserModificationAuditPreviewAdminSerializer,
)
from core.authz import IsSuperUser
from core.const.tag import OpenAPITag
from core.pagination import AdminPagination
from core.viewset.json_schema_viewset import JsonSchemaMixin
from django.db import models, transaction
from drf_spectacular import utils
from drf_standardized_errors.openapi_serializers import (
    ValidationErrorEnum,
    ValidationErrorResponseSerializer,
    ValidationErrorSerializer,
)
from event.presentation.models import Presentation
from participant_portal_api.models import ModificationAudit, ModificationAuditComment
from rest_framework import decorators, mixins, request, response, serializers, status
from user.models import UserExt

MODEL_SERIALIZER_MAP: dict[models.Model, type[serializers.Serializer]] = {
    Presentation: PresentationModificationAuditPreviewAdminSerializer,
    UserExt: UserModificationAuditPreviewAdminSerializer,
}


@utils.extend_schema_view(list=utils.extend_schema(tags=[OpenAPITag.ADMIN_MODIFICATION_AUDIT]))
class ModificationAuditAdminViewSet(JsonSchemaMixin, mixins.ListModelMixin):
    serializer_class = ModificationAuditResponseAdminSerializer
    permission_classes = [IsSuperUser]
    filterset_class = ModificationAuditAdminFilterSet
    pagination_class = AdminPagination
    # requester_id 가 병합된 요청자를 따라갈 때 추가 조회가 없도록 병합 대상도 읽는다.
    queryset = (
        ModificationAudit.objects.filter_active()
        .prefetch_related(
            models.Prefetch("comments", queryset=ModificationAuditComment.objects.select_related_with_user())
        )
        .select_related_with_user("created_by__merged_to")
    )

    def get_queryset(self) -> models.QuerySet[ModificationAudit]:
        # 승인·반려·철회가 동시에 들어와도 하나만 처리되고 결과 메일도 한 번만 가도록 잠근다.
        if self.action in ("approve_audit", "reject_audit"):
            return super().get_queryset().select_for_update(of=("self",))
        return super().get_queryset()

    @utils.extend_schema(
        tags=[OpenAPITag.ADMIN_MODIFICATION_AUDIT],
        responses={
            status.HTTP_200_OK: utils.PolymorphicProxySerializer(
                component_name="ModificationAuditPreviewAdmin",
                serializers=list(MODEL_SERIALIZER_MAP.values()),
                resource_type_field_name=None,
            ),
            status.HTTP_400_BAD_REQUEST: ValidationErrorResponseSerializer,
        },
    )
    @decorators.action(detail=True, methods=["get"], url_path="preview")
    def preview_modification_audit(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        audit: ModificationAudit = self.get_object()

        if serializer := MODEL_SERIALIZER_MAP.get(audit.instance_type.model_class()):
            return response.Response(data=serializer(audit, context={"request": request}).data)

        return response.Response(
            data=ValidationErrorResponseSerializer(
                instance={
                    "type": ValidationErrorEnum.VALIDATION_ERROR,
                    "errors": ValidationErrorSerializer(
                        instance=[
                            {
                                "code": "modification_audit_preview_error",
                                "detail": f"지원하지 않는 모델: {audit.instance_type.model_class().__name__}",
                                "attr": "instance",
                            }
                        ],
                        many=True,
                    ).data,
                },
            ).data,
            status=status.HTTP_400_BAD_REQUEST,
        )

    @utils.extend_schema(tags=[OpenAPITag.ADMIN_MODIFICATION_AUDIT])
    @decorators.action(detail=True, methods=["patch"], url_path="approve")
    @transaction.atomic
    def approve_audit(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        serializer = ModificationAuditApprovalAdminSerializer(self.get_object(), data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()

        return response.Response(data=self.get_serializer(instance).data)

    @utils.extend_schema(tags=[OpenAPITag.ADMIN_MODIFICATION_AUDIT])
    @decorators.action(detail=True, methods=["patch"], url_path="reject")
    @transaction.atomic
    def reject_audit(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        serializer = ModificationAuditRejectionAdminSerializer(self.get_object(), data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()

        return response.Response(data=self.get_serializer(instance).data)
