import re

from cms.models import DomainGroup, Page, Section, Sitemap
from core.const.regex import HOSTNAME_REGEX
from core.const.serializer import COMMON_ADMIN_FIELDS
from core.serializer.base_abstract_serializer import BaseAbstractSerializer
from core.serializer.json_schema_serializer import JsonSchemaSerializer
from core.util.timespan import TimeSpan
from django.db import IntegrityError, transaction
from rest_framework import serializers

_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*://")


def _to_host(value: str) -> str:
    # 브라우저 주소창에서 복사한 값도 받는다. 포트는 떼지 않아 형식 검사에서 거절된다.
    return re.split(r"[/?#]", _SCHEME_RE.sub("", value.strip().lower()), maxsplit=1)[0]


class DomainGroupAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    # DRF가 ArrayField를 자동 매핑하면 inner CharField의 validator를 raw input(정규화 전)에 적용해 정상 입력도 거부됨.
    # 이를 막기 위해 inner validator 없는 ListField로 재정의하고, 정규화 + format 검증 + 그룹 간 중복 검증을 validate_domains에서 명시적으로 수행.
    domains = serializers.ListField(
        child=serializers.CharField(),
        allow_empty=False,
        help_text="https:// 없이 호스트만 입력합니다 (예: 2026.pycon.kr). 주소를 붙여 넣으면 스킴과 경로는 떼고 저장합니다.",
    )
    delete_blocked_reason = serializers.SerializerMethodField(
        help_text="삭제할 수 없으면 그 이유, 삭제할 수 있으면 null"
    )

    class Meta:
        model = DomainGroup
        fields = COMMON_ADMIN_FIELDS + ("name", "domains", "delete_blocked_reason")

    def get_delete_blocked_reason(self, obj: DomainGroup) -> str | None:
        if "active_domain_group_count" not in self.context:
            self.context["active_domain_group_count"] = DomainGroup.objects.filter_active().count()
        return obj.get_delete_blocked_reason(self.context["active_domain_group_count"])

    def validate_domains(self, value: list[str]) -> list[str]:
        if not (normalized := list({c for v in value if (c := _to_host(v))})):
            raise serializers.ValidationError("도메인 목록이 비어있을 수 없습니다.")

        if invalid := [d for d in normalized if not HOSTNAME_REGEX.match(d)]:
            raise serializers.ValidationError(
                [
                    f"`{d}` 도메인이 올바른 호스트 형식이 아닙니다 (스킴/포트/경로/쿼리는 포함할 수 없습니다)."
                    for d in invalid
                ]
            )

        overlap_qs = DomainGroup.objects.filter_active().filter(domains__overlap=normalized)
        if self.instance and self.instance.pk:
            overlap_qs = overlap_qs.exclude(pk=self.instance.pk)

        if conflict := overlap_qs.first():
            shared = sorted(set(normalized) & set(conflict.domains))
            err_msg = f"`{', '.join(shared)}` 도메인이 이미 `{conflict.name}` 그룹에 등록되어 있습니다."
            raise serializers.ValidationError(err_msg)

        return normalized

    @transaction.atomic
    def save(self, **kwargs):
        try:
            instance = super().save(**kwargs)
        except IntegrityError as e:
            # DB-level overlap trigger가 race condition을 잡아낸 경우 (app-level 검사가 통과한 동시 요청).
            if "cms_domaingroup_domains_no_overlap" in str(e):
                raise serializers.ValidationError({"domains": "도메인이 이미 다른 그룹에 등록되어 있습니다."}) from e
            raise

        if not instance.sitemaps.filter_active().exists():
            page = Page.objects.create(title=instance.name, subtitle=instance.name)
            Section.objects.create(page=page, order=0, body="")
            Sitemap.objects.create(domain_group=instance, name=instance.name, route_code="", page=page)
        return instance


class SitemapAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    class Meta:
        model = Sitemap
        fields = COMMON_ADMIN_FIELDS + (
            "domain_group",
            "parent_sitemap",
            "route_code",
            "order",
            "page",
            "external_link",
            "name_ko",
            "name_en",
            "hide",
            "display_start_at",
            "display_end_at",
        )

    def validate_route_code(self, value: str) -> str:
        if not re.match(r"^[a-zA-Z0-9_-]*$", value):
            raise serializers.ValidationError("주소(route_code)는 영문·숫자·밑줄(_)·하이픈(-)만 쓸 수 있습니다.")

        return value

    def validate_external_link(self, value: str | None) -> str | None:
        # 빈 string인 경우 None으로 처리
        return value or None

    def validate_parent_sitemap(self, value: Sitemap | None) -> Sitemap | None:
        if not value:
            return None

        # 순환 참조를 방지하기 위한 검증
        parent_sitemap = value
        while parent_sitemap:
            if parent_sitemap == self.instance:
                raise serializers.ValidationError("자기 자신이나 하위 메뉴를 상위 메뉴로 고를 수 없습니다.")
            parent_sitemap = parent_sitemap.parent_sitemap

        return value

    def validate(self, attrs: dict) -> dict:
        start = attrs.get("display_start_at", getattr(self.instance, "display_start_at", None))
        end = attrs.get("display_end_at", getattr(self.instance, "display_end_at", None))
        if TimeSpan(start, end).is_inverted:
            raise serializers.ValidationError({"display_start_at": "노출 시작은 노출 종료 이전이어야 합니다."})

        page = attrs.get("page", getattr(self.instance, "page", None))
        external_link = attrs.get("external_link", getattr(self.instance, "external_link", None))

        if not (page or external_link):
            raise serializers.ValidationError("페이지나 외부 링크 중 하나를 골라 주세요.")
        if page and external_link:
            raise serializers.ValidationError("페이지와 외부 링크는 하나만 지정할 수 있습니다.")

        merged = {**attrs}
        if self.instance is not None:
            for field in ("domain_group", "parent_sitemap", "route_code"):
                merged.setdefault(field, getattr(self.instance, field, None))

        duplicates = Sitemap.objects.filter_active().filter(
            domain_group=merged.get("domain_group"),
            parent_sitemap=merged.get("parent_sitemap"),
            route_code=merged.get("route_code") or "",
        )
        if self.instance is not None:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            msg = "같은 도메인 그룹의 같은 상위 메뉴 아래에 같은 주소(route_code)가 이미 있습니다."
            raise serializers.ValidationError({"route_code": msg})

        return attrs


class PageAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    class Meta:
        model = Page
        fields = COMMON_ADMIN_FIELDS + (
            "title_ko",
            "title_en",
            "css",
            "show_top_title_banner",
            "show_bottom_sponsor_banner",
        )


class SectionAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    page = serializers.PrimaryKeyRelatedField(queryset=Page.objects.filter_active(), required=False)

    class Meta:
        model = Section
        fields = COMMON_ADMIN_FIELDS + ("page", "order", "css", "body_ko", "body_en")
