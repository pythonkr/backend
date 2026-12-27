import unicodedata

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.uploadedfile import UploadedFile
from file.models import PublicFile
from rest_framework import serializers


class PublicFileUploadSerializer(serializers.Serializer):
    file = serializers.FileField()

    def validate_file(self, file: UploadedFile) -> UploadedFile:
        # macOS 가 보내는 한글 파일명은 자모로 풀려(NFD) 글자 수가 늘어난다.
        file.name = unicodedata.normalize("NFC", file.name)
        return file

    def create(self, validated_data: dict) -> PublicFile:
        new_file = PublicFile(file=validated_data["file"])
        new_file.clean()

        if new_file.hash and (existing_file := PublicFile.objects.filter(hash=new_file.hash).first()):
            return existing_file

        try:
            new_file.save()
        except SuspiciousFileOperation as e:
            # 첫 마침표 뒤는 모두 확장자로 취급돼 스토리지가 줄이지 못한다.
            raise serializers.ValidationError(
                {"file": "사용할 수 없는 파일 이름입니다. 이름을 짧게 하거나 마침표를 빼고 다시 올려주세요."},
                code="invalid_filename",
            ) from e

        return new_file
