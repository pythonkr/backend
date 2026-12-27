import errno
import unicodedata

from django.core.exceptions import SuspiciousFileOperation
from file.models import PublicFile
from rest_framework import serializers


class PublicFileUploadSerializer(serializers.Serializer):
    file = serializers.FileField()

    def create(self, validated_data: dict) -> PublicFile:
        file = validated_data["file"]
        # macOS 가 보내는 한글 파일명은 자모로 풀려(NFD) 글자 수가 늘어난다.
        file.name = unicodedata.normalize("NFC", file.name)

        new_file = PublicFile(file=file)
        new_file.clean()

        if new_file.hash and (existing_file := PublicFile.objects.filter(hash=new_file.hash).first()):
            return existing_file

        try:
            new_file.save()
        except (SuspiciousFileOperation, OSError) as e:
            # 스토리지는 첫 마침표 앞만 줄일 수 있고, 리눅스는 100자 이하여도 255바이트를 넘으면 거절한다.
            if isinstance(e, OSError) and e.errno != errno.ENAMETOOLONG:
                raise
            raise serializers.ValidationError(
                {"file": "사용할 수 없는 파일 이름입니다. 이름을 짧게 하거나 마침표를 빼고 다시 올려주세요."},
                code="invalid_filename",
            ) from e

        return new_file
