from admin_api.serializers.external_api.google_oauth2 import (
    GoogleOAuth2AdminAccessTokenSerializer,
    GoogleOAuth2AdminSerializer,
)
from core.authz import IsSuperUser
from core.const.tag import OpenAPITag
from core.pagination import AdminPagination
from core.util.google_api import fetch_token_email
from core.viewset.json_schema_viewset import JsonSchemaMixin
from core.viewset.selectables_viewset import SelectablesMixin
from drf_spectacular.utils import extend_schema, extend_schema_view
from external_api.google_oauth2.models import GoogleOAuth2
from rest_framework import decorators, request, response, status, viewsets

ADMIN_METHODS = ["list", "retrieve", "create", "partial_update", "destroy"]


@extend_schema_view(**{m: extend_schema(tags=[OpenAPITag.ADMIN_EXT_API_GOOGLE_OAUTH2]) for m in ADMIN_METHODS})
class GoogleOAuth2AdminViewSet(JsonSchemaMixin, SelectablesMixin, viewsets.ModelViewSet):
    pagination_class = AdminPagination
    http_method_names = ["get", "post", "patch", "delete"]
    serializer_class = GoogleOAuth2AdminSerializer
    permission_classes = [IsSuperUser]
    queryset = GoogleOAuth2.objects.filter_active().select_related_with_user().order_by("-created_at", "pk")

    @extend_schema(
        tags=[OpenAPITag.ADMIN_EXT_API_GOOGLE_OAUTH2],
        request=None,
        responses={status.HTTP_200_OK: GoogleOAuth2AdminAccessTokenSerializer},
    )
    @decorators.action(detail=True, methods=["post"], url_path="access-token")
    def issue_access_token(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        instance = self.get_object()
        data = GoogleOAuth2AdminAccessTokenSerializer(instance=instance).data
        # 이전에 등록한 토큰도 확인하는 김에 계정 이메일을 채워 이름으로 쓴다.
        email = data["email"] or (data["is_valid"] and fetch_token_email(data["access_token"], token_info={}))
        if email and email != instance.email:
            GoogleOAuth2.objects.filter(pk=instance.pk).update(email=email)
        if not data["is_valid"]:
            return response.Response(
                data={"detail": f"Failed to issue access token: {data['error']}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return response.Response(data=data)
