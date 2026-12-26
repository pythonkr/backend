from admin_api.filtersets.user import UserAdminFilterSet
from admin_api.serializers.mcp_token import McpTokenIssueAdminSerializer
from admin_api.serializers.user import (
    OrganizationAdminSerializer,
    UserAdminPasswordChangeSerializer,
    UserAdminPasswordResetResponseSerializer,
    UserAdminSerializer,
    UserAdminSignInSerializer,
)
from core.authn.mcp_jwt import McpJwtTokenSerializer
from core.authz import IsSuperUser
from core.const.account import generate_random_password
from core.const.tag import OpenAPITag
from core.pagination import AdminPagination
from core.viewset.json_schema_viewset import JsonSchemaMixin
from core.viewset.selectables_viewset import SelectablesMixin
from django.contrib.auth import login, logout
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import decorators, mixins, request, response, status, viewsets
from rest_framework.exceptions import ValidationError
from user.models import UserExt
from user.models.mcp_token import McpToken
from user.models.organization import Organization

USER_ADMIN_METHODS = ["list", "retrieve", "create", "partial_update"]
ADMIN_METHODS = USER_ADMIN_METHODS + ["destroy"]


@extend_schema_view(**{m: extend_schema(tags=[OpenAPITag.ADMIN_USER]) for m in USER_ADMIN_METHODS})
class UserAdminViewSet(
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    JsonSchemaMixin,
    SelectablesMixin,
    viewsets.GenericViewSet,
):
    pagination_class = AdminPagination
    http_method_names = ["get", "post", "patch", "delete"]
    serializer_class = UserAdminSerializer
    permission_classes = [IsSuperUser]
    filterset_class = UserAdminFilterSet
    # 비활성·병합된 계정도 찾아 다시 켤 수 있어야 한다. 선택 목록은 SelectablesMixin 이 활성 계정만 준다.
    queryset = UserExt.objects.prefetch_related("emailaddress_set", "socialaccount_set").order_by("-date_joined", "pk")

    def get_serializer_context(self) -> dict:
        context = super().get_serializer_context()
        if self.action == "list":
            context["skip_dooray_connection_check"] = True
        elif (
            self.action == "retrieve"
            and self.request.user.is_authenticated
            and str(self.request.user.pk) == self.kwargs.get("pk")
        ):
            context["show_dooray_api_key_suffix"] = True
        return context

    def create(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)

        data = serializer.data
        data["password"] = serializer._generated_password
        headers = self.get_success_headers(data)
        return response.Response(data=data, status=status.HTTP_201_CREATED, headers=headers)

    @extend_schema(tags=[OpenAPITag.ADMIN_ACCOUNT], responses={status.HTTP_200_OK: UserAdminSerializer})
    @decorators.action(detail=False, methods=["GET"], permission_classes=[])
    def me(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        if not request.user.is_authenticated:
            return response.Response(status=status.HTTP_401_UNAUTHORIZED)

        return response.Response(data=UserAdminSerializer(request.user).data)

    @extend_schema(
        tags=[OpenAPITag.ADMIN_ACCOUNT],
        request=UserAdminSignInSerializer,
        responses={status.HTTP_200_OK: UserAdminSerializer},
    )
    @decorators.action(detail=False, methods=["POST"], url_path="signin", permission_classes=[])
    def signin(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        serializer = UserAdminSignInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        login(request=request, user=serializer.user, backend="django.contrib.auth.backends.ModelBackend")
        return response.Response(data=UserAdminSerializer(serializer.user).data)

    @extend_schema(tags=[OpenAPITag.ADMIN_ACCOUNT], responses={status.HTTP_204_NO_CONTENT: None})
    @decorators.action(detail=False, methods=["DELETE"], url_path="signout", permission_classes=[])
    def signout(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        logout(request=request)
        return response.Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        tags=[OpenAPITag.ADMIN_USER],
        responses={status.HTTP_200_OK: UserAdminPasswordResetResponseSerializer},
    )
    @decorators.action(detail=True, methods=["DELETE"], url_path="password")
    def reset_password(self, *args: tuple, **kwargs: dict) -> response.Response:
        new_password = generate_random_password()

        user: UserExt = self.get_object()
        user.set_password(new_password)
        user.save(update_fields=["password"])
        return response.Response(
            data={"password": new_password},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        tags=[OpenAPITag.ADMIN_MCP_TOKEN],
        request=McpTokenIssueAdminSerializer,
        responses={
            status.HTTP_201_CREATED: OpenApiResponse(
                response={"type": "object", "properties": {"token": {"type": "string"}}}
            )
        },
    )
    @decorators.action(detail=True, methods=["POST"], url_path="mcp-token")
    def issue_mcp_token(self, *args: tuple, **kwargs: dict) -> response.Response:
        user = self.get_object()
        if not user.is_superuser:
            raise ValidationError("MCP 토큰은 슈퍼유저에게만 발급할 수 있습니다.")

        params = McpTokenIssueAdminSerializer(data=self.request.data)
        params.is_valid(raise_exception=True)
        token = McpToken.objects.create(user=user, name=params.validated_data.get("name", ""))
        return response.Response(
            data={"token": McpJwtTokenSerializer.issue_for(token)},
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        tags=[OpenAPITag.ADMIN_ACCOUNT],
        request=UserAdminPasswordChangeSerializer,
        responses={status.HTTP_200_OK: UserAdminSerializer},
    )
    @decorators.action(detail=False, methods=["POST"], url_path="password", permission_classes=[IsSuperUser])
    def change_password(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        serializer = UserAdminPasswordChangeSerializer(data=request.data, instance=request.user)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return response.Response(data=UserAdminSerializer(serializer.instance).data)


@extend_schema_view(**{m: extend_schema(tags=[OpenAPITag.ADMIN_USER]) for m in ADMIN_METHODS})
class OrganizationAdminViewSet(JsonSchemaMixin, SelectablesMixin, viewsets.ModelViewSet):
    pagination_class = AdminPagination
    http_method_names = ["get", "post", "patch", "delete"]
    serializer_class = OrganizationAdminSerializer
    permission_classes = [IsSuperUser]
    queryset = Organization.objects.filter_active().select_related_with_user().order_by("-created_at", "pk")
