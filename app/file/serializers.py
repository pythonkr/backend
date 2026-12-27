import os
import unicodedata

from django.core.exceptions import SuspiciousFileOperation
from file.models import PublicFile
from rest_framework import serializers

_FILE_FIELD = PublicFile._meta.get_field("file")
_COLLISION_SUFFIX_LENGTH = 8  # 이름이 겹치면 스토리지가 "_" 와 7자를 덧붙인다.
_MAX_FILENAME_LENGTH = _FILE_FIELD.max_length - len(_FILE_FIELD.upload_to) - _COLLISION_SUFFIX_LENGTH
_MAX_EXTENSION_LENGTH = 10  # 이보다 길면 확장자가 아니라 이름 중간의 마침표로 본다.
_MAX_FILENAME_BYTES = 255 - _COLLISION_SUFFIX_LENGTH  # 리눅스의 파일명 제한


def _shorten_filename(filename: str) -> str:
    # macOS 가 보내는 한글 파일명은 자모로 풀려(NFD) 글자 수가 늘어난다.
    filename = unicodedata.normalize("NFC", filename)
    root, ext = os.path.splitext(filename)
    if len(ext) > _MAX_EXTENSION_LENGTH:
        root, ext = filename, ""
    while len(root + ext) > _MAX_FILENAME_LENGTH or len((root + ext).encode()) > _MAX_FILENAME_BYTES:
        root = root[:-1]
    return root + ext


class PublicFileUploadSerializer(serializers.Serializer):
    file = serializers.FileField()

    def create(self, validated_data: dict) -> PublicFile:
        file = validated_data["file"]
        file.name = _shorten_filename(file.name)

        new_file = PublicFile(file=file)
        new_file.clean()

        if new_file.hash and (existing_file := PublicFile.objects.filter(hash=new_file.hash).first()):
            return existing_file

        try:
            new_file.save()
        except SuspiciousFileOperation as e:
            raise serializers.ValidationError(
                {"file": "사용할 수 없는 파일 이름입니다. 이름을 바꿔 다시 올려주세요."},
                code="invalid_filename",
            ) from e

        return new_file
