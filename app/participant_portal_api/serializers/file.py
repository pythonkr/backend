from django.core.files.uploadedfile import UploadedFile
from django.core.validators import FileExtensionValidator
from file.models import PublicFile
from file.serializers import PublicFileUploadSerializer
from rest_framework import serializers

ALLOWED_IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "gif")


class PublicFilePortalSerializer(serializers.ModelSerializer):
    file = serializers.FileField(read_only=True)
    name = serializers.CharField(read_only=True, source="file.name")

    class Meta:
        model = PublicFile
        fields = ("id", "file", "name", "created_at")


class PublicFilePortalUploadSerializer(PublicFileUploadSerializer):
    def validate_file(self, file: UploadedFile) -> UploadedFile:
        # 필드 validators 로 넣으면 OpenAPI 의 file 본문에 확장자 pattern 이 붙는다.
        FileExtensionValidator(ALLOWED_IMAGE_EXTENSIONS)(file)
        return super().validate_file(file)
