from __future__ import annotations

import typing

from admin_api.filtersets.cms import PageAdminFilterSet
from admin_api.serializers.cms import (
    DomainGroupAdminSerializer,
    PageAdminSerializer,
    SectionAdminSerializer,
    SitemapAdminSerializer,
)
from cms.models import DomainGroup, Page, Section, Sitemap
from core.authz import IsSuperUser
from core.const.tag import OpenAPITag
from core.pagination import AdminPagination
from core.viewset.json_schema_viewset import JsonSchemaMixin
from core.viewset.selectables_viewset import SelectablesMixin
from django.db import transaction
from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema, extend_schema_view, inline_serializer
from drf_standardized_errors.openapi_serializers import (
    ValidationErrorEnum,
    ValidationErrorResponseSerializer,
    ValidationErrorSerializer,
)
from rest_framework import decorators, exceptions, request, response, status, viewsets

ADMIN_METHODS = ["list", "retrieve", "create", "update", "partial_update", "destroy"]


@extend_schema_view(**{m: extend_schema(tags=[OpenAPITag.ADMIN_CMS]) for m in ADMIN_METHODS})
class DomainGroupAdminViewSet(JsonSchemaMixin, SelectablesMixin, viewsets.ModelViewSet):
    pagination_class = AdminPagination
    http_method_names = ["get", "post", "patch", "delete"]
    serializer_class = DomainGroupAdminSerializer
    permission_classes = [IsSuperUser]
    queryset = (
        DomainGroup.objects.filter_active()
        .select_related_with_user()
        .annotate(
            active_sitemap_count=Count("sitemaps", filter=Q(sitemaps__deleted_at__isnull=True)),
            root_sitemap_count=Count(
                "sitemaps", filter=Q(sitemaps__deleted_at__isnull=True, sitemaps__parent_sitemap__isnull=True)
            ),
        )
        .order_by("-created_at", "pk")
    )

    def perform_destroy(self, instance: DomainGroup) -> None:
        if reason := instance.get_delete_blocked_reason():
            raise exceptions.ValidationError(reason)

        active = list(instance.sitemaps.filter_active())
        is_lone_root = len(active) == 1

        with transaction.atomic():
            if is_lone_root:
                active[0].delete()
            instance.delete()


class SectionData(typing.TypedDict):
    id: typing.NotRequired[str]
    page_id: typing.NotRequired[str]
    order: int
    css: typing.NotRequired[str]
    body_ko: str
    body_en: str


@extend_schema_view(**{m: extend_schema(tags=[OpenAPITag.ADMIN_CMS]) for m in ADMIN_METHODS})
class SitemapAdminViewSet(JsonSchemaMixin, SelectablesMixin, viewsets.ModelViewSet):
    pagination_class = AdminPagination
    http_method_names = ["get", "post", "patch", "delete"]
    serializer_class = SitemapAdminSerializer
    permission_classes = [IsSuperUser]
    queryset = Sitemap.objects.filter_active().select_related_with_user("domain_group", *Sitemap.choices_select_related)
    filterset_fields = ["domain_group"]

    def perform_destroy(self, instance: Sitemap) -> None:
        # 삭제는 soft delete 라 하위 메뉴가 지워진 부모를 계속 가리키게 된다.
        if instance.children.filter_active().exists():
            raise exceptions.ValidationError(
                "하위 메뉴가 있어 삭제할 수 없습니다. 하위 메뉴를 먼저 옮기거나 삭제해주세요."
            )
        super().perform_destroy(instance)


@extend_schema_view(**{m: extend_schema(tags=[OpenAPITag.ADMIN_CMS]) for m in ADMIN_METHODS})
class PageAdminViewSet(JsonSchemaMixin, SelectablesMixin, viewsets.ModelViewSet):
    pagination_class = AdminPagination
    serializer_class = PageAdminSerializer
    permission_classes = [IsSuperUser]
    filterset_class = PageAdminFilterSet
    queryset = Page.objects.filter_active().select_related_with_user().order_by("-created_at", "pk")

    @staticmethod
    def _response_section_validation_error(detail: str) -> response.Response:
        return response.Response(
            data=ValidationErrorResponseSerializer(
                instance={
                    "type": ValidationErrorEnum.VALIDATION_ERROR,
                    "errors": ValidationErrorSerializer(
                        instance=[
                            {
                                "code": "section_validation_error",
                                "detail": detail,
                                "attr": "sections",
                            },
                        ],
                        many=True,
                    ).data,
                },
            ).data,
            status=status.HTTP_400_BAD_REQUEST,
        )

    @extend_schema(tags=[OpenAPITag.ADMIN_CMS], responses={status.HTTP_200_OK: SectionAdminSerializer(many=True)})
    @decorators.action(detail=True, methods=["get"], url_path="section", pagination_class=None, filter_backends=[])
    def list_sections(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        if not (page_id := kwargs.get("pk")):
            return self._response_section_validation_error("페이지 ID가 제공되지 않았습니다.")

        return response.Response(
            data=SectionAdminSerializer(
                instance=(
                    Section.objects.filter_active().filter(page_id=page_id).select_related_with_user().order_by("order")
                ),
                many=True,
            ).data,
        )

    @extend_schema(
        tags=[OpenAPITag.ADMIN_CMS],
        request=inline_serializer(
            name="SectionBulkUpdateRequest", fields={"sections": SectionAdminSerializer(many=True)}
        ),
        responses={
            status.HTTP_200_OK: SectionAdminSerializer(many=True),
            status.HTTP_400_BAD_REQUEST: ValidationErrorResponseSerializer,
        },
    )
    @decorators.action(
        detail=True, methods=["put"], url_path="section/bulk-update", pagination_class=None, filter_backends=[]
    )
    @transaction.atomic
    def bulk_update_sections(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        if not (page_id := kwargs.get("pk")):
            return self._response_section_validation_error("페이지 ID가 제공되지 않았습니다.")

        section_qs = Section.objects.filter_active().filter(page_id=page_id).order_by("order")
        sections_data: list[SectionData] = request.data.get("sections", [])
        if not isinstance(sections_data, list):
            return self._response_section_validation_error("섹션 데이터는 리스트 형식이어야 합니다.")
        if not sections_data:
            return self._response_section_validation_error("섹션 데이터가 비어 있습니다.")

        id_in_new_sections = {sid for section_datum in sections_data if (sid := section_datum.get("id"))}
        section_qs.exclude(id__in=id_in_new_sections).delete()

        for section_datum in sections_data:
            section_id = section_datum.get("id")
            section_datum["page"] = page_id
            section_instance: Section | None = section_id and section_qs.filter(id=section_id).first()

            if section_id and not section_instance:
                return self._response_section_validation_error(f"<{section_id}> 섹션이 존재하지 않습니다.")

            serializer = SectionAdminSerializer(instance=section_instance, data=section_datum)
            serializer.is_valid(raise_exception=True)
            serializer.save()

        return response.Response(data=SectionAdminSerializer(instance=section_qs, many=True).data)
