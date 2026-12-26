from admin_api.filtersets.file import PublicFileAdminFilterSet
from admin_api.serializers.file import PublicFileAdmimUploadSerializer, PublicFileAdminSerializer
from core.authz import IsSuperUser
from core.const.tag import OpenAPITag
from core.pagination import AdminPagination
from core.viewset.json_schema_viewset import JsonSchemaMixin
from core.viewset.reject_destroy_in_use_viewset import in_use_error
from core.viewset.selectables_viewset import SelectablesMixin
from django.db import transaction
from django.db.models import ProtectedError
from drf_spectacular import utils
from file.models import PublicFile
from file.usages import find_public_file_usages
from rest_framework import decorators, mixins, parsers, request, response, serializers, status, viewsets

ADMIN_METHODS = ["list", "retrieve", "destroy"]


@utils.extend_schema_view(**{m: utils.extend_schema(tags=[OpenAPITag.ADMIN_PUBLIC_FILE]) for m in ADMIN_METHODS})
class PublicFileAdminViewSet(
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    mixins.ListModelMixin,
    JsonSchemaMixin,
    SelectablesMixin,
    viewsets.GenericViewSet,
):
    pagination_class = AdminPagination
    serializer_class = PublicFileAdminSerializer
    permission_classes = [IsSuperUser]
    filterset_class = PublicFileAdminFilterSet
    queryset = PublicFile.objects.filter_active().select_related_with_user().order_by("-created_at", "pk")

    @transaction.atomic
    def perform_destroy(self, instance: PublicFile) -> None:
        instance = PublicFile.objects.select_for_update().get(pk=instance.pk)
        usages = find_public_file_usages(instance)
        if usages.in_use:
            raise in_use_error(usages.in_use)
        if usages.referenced_by_deleted:
            # 삭제된 데이터의 기록이 가리키고 있어 목록에서만 숨기고 저장소 파일은 남긴다.
            instance.delete()
            return

        try:
            PublicFile.objects.filter(pk=instance.pk).hard_delete()
        except ProtectedError as e:  # 확인한 뒤에 누군가 이 파일을 연결했다
            raise in_use_error(["방금 연결된 데이터"]) from e
        # 기록을 지워야 같은 이름으로 다시 올릴 수 있다. 저장소 파일은 커밋 뒤에 지운다.
        storage, name = instance.file.storage, instance.file.name
        transaction.on_commit(lambda: storage.delete(name), robust=True)

    @utils.extend_schema(
        tags=[OpenAPITag.ADMIN_PUBLIC_FILE],
        responses={status.HTTP_201_CREATED: PublicFileAdminSerializer},
    )
    @decorators.action(
        detail=False,
        methods=["post"],
        url_path="upload",
        serializer_class=PublicFileAdmimUploadSerializer,
        parser_classes=[parsers.MultiPartParser, parsers.FileUploadParser],
    )
    def upload(self, request: request.Request, *args: tuple, **kwargs: dict) -> response.Response:
        if "file" not in request.FILES:
            raise serializers.ValidationError({"file": "This field is required."})

        serializer = PublicFileAdmimUploadSerializer(data=request.FILES)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()

        file_data = PublicFileAdminSerializer(instance=instance).data
        return response.Response(data=file_data, status=status.HTTP_201_CREATED)
