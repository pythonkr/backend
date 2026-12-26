from allauth.account.models import EmailAddress
from django.db.models import Exists, OuterRef, Q, QuerySet
from django_filters import rest_framework as filters
from user.models import UserExt


class UserAdminFilterSet(filters.FilterSet):
    username = filters.CharFilter(lookup_expr="icontains")
    email = filters.CharFilter(method="filter_email", help_text="계정 이메일이나 등록된 보조 이메일")
    nickname = filters.CharFilter(lookup_expr="icontains")
    date_joined_after = filters.DateTimeFilter(field_name="date_joined", lookup_expr="gte")
    date_joined_before = filters.DateTimeFilter(field_name="date_joined", lookup_expr="lte")

    def filter_email(self, queryset: QuerySet[UserExt], name: str, value: str) -> QuerySet[UserExt]:
        other = EmailAddress.objects.filter(user=OuterRef("pk"), email__icontains=value)
        return queryset.filter(Q(email__icontains=value) | Exists(other))

    class Meta:
        model = UserExt
        fields = [
            "username",
            "email",
            "nickname",
            "is_active",
            "is_staff",
            "is_superuser",
            "date_joined_after",
            "date_joined_before",
        ]
