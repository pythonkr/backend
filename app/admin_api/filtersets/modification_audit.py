from django_filters import rest_framework as filters
from participant_portal_api.models import AUDIT_TARGETS, ModificationAudit


class ModificationAuditAdminFilterSet(filters.FilterSet):
    status = filters.MultipleChoiceFilter(choices=ModificationAudit.Status.choices)
    action = filters.MultipleChoiceFilter(choices=ModificationAudit.Action.choices)
    instance_type = filters.ChoiceFilter(
        field_name="instance_type__model",
        choices=[
            (model._meta.model_name, label.label_ko)
            for model, label in AUDIT_TARGETS.items()
            if model in ModificationAudit.REGISTERED_INSTANCE_TYPES
        ],
    )
    created_after = filters.DateTimeFilter(field_name="created_at", lookup_expr="gte")
    created_before = filters.DateTimeFilter(field_name="created_at", lookup_expr="lte")
