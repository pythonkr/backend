import errno
import os
import unicodedata

from django.core.exceptions import SuspiciousFileOperation
from file.models import PublicFile
from rest_framework import serializers

_FILE_FIELD = PublicFile._meta.get_field("file")
_COLLISION_SUFFIX_LENGTH = 8  # 이름이 겹치면 스토리지가 "_" 와 7자를 덧붙인다.
_MAX_FILENAME_LENGTH = _FILE_FIELD.max_length - len(_FILE_FIELD.upload_to) - _COLLISION_SUFFIX_LENGTH
_MAX_FILENAME_BYTES = 255 - _COLLISION_SUFFIX_LENGTH  # 리눅스의 파일명 제한


def _shorten_filename(filename: str) -> str:
    # macOS 가 보내는 한글 파일명은 자모로 풀려(NFD) 글자 수가 늘어난다.
    root, ext = os.path.splitext(unicodedata.normalize("NFC", filename))
    while len(root) > 1 and (
        len(root + ext) > _MAX_FILENAME_LENGTH or len((root + ext).encode()) > _MAX_FILENAME_BYTES
    ):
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
        except (SuspiciousFileOperation, OSError) as e:
            if isinstance(e, OSError) and e.errno != errno.ENAMETOOLONG:
                raise
            raise serializers.ValidationError(
                {"file": "사용할 수 없는 파일 이름입니다. 이름과 확장자를 짧게 바꿔 다시 올려주세요."},
                code="invalid_filename",
            ) from e

        return new_file
