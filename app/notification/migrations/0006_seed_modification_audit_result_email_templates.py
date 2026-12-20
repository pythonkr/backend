import json
from pathlib import Path

from django.conf import settings
from django.db import migrations

_SEED_DIR = Path(__file__).parent.parent / "seed"
_TEMPLATE_CODES = ("modification_audit_approved", "modification_audit_rejected")


def seed_templates(apps, schema_editor):
    EmailNotificationTemplate = apps.get_model("notification", "EmailNotificationTemplate")
    for code in _TEMPLATE_CODES:
        seed = json.loads((_SEED_DIR / f"{code}.email.json").read_text(encoding="utf-8"))
        EmailNotificationTemplate.objects.get_or_create(
            code=code,
            deleted_at=None,
            defaults={
                "title": seed["title"],
                "description": seed["description"],
                "sent_from": settings.EMAIL_HOST_USER,
                "data": json.dumps(seed["data"], ensure_ascii=False),
                "editor_source": json.dumps(seed["editor_source"], ensure_ascii=False, indent=2),
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("notification", "0005_sent_to_dedupe_key"),
    ]

    operations = [
        # 발송 이력이 템플릿을 PROTECT 로 참조하므로 되돌릴 때 지우지 않는다.
        migrations.RunPython(seed_templates, migrations.RunPython.noop),
    ]
