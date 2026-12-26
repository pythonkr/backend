from dataclasses import replace
from functools import cached_property
from hashlib import sha256
from json import dumps as json_dumps
from typing import Any

from admin_api.serializers.notification import HISTORY_ADMIN_SERIALIZER_BY_CHANNEL, OWN_CONTACT_MISSING_MESSAGE
from core.const.serializer import COMMON_ADMIN_FIELDS
from core.exception_handler import ConflictError
from core.serializer.base_abstract_serializer import BaseAbstractSerializer
from core.serializer.json_schema_serializer import JsonSchemaSerializer
from django.core.serializers.json import DjangoJSONEncoder
from notification.channels import NotificationChannel
from notification.recipients import RecipientRow, ResolvedRecipients, SkipCode, get_own_contact, resolve_recipients
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail
from shop.order.models import (
    CustomerInfo,
    Order,
    OrderProductOptionRelation,
    OrderProductRelation,
    OrderProductRelationTag,
    TicketInfo,
)
from shop.payment_history.models import PaymentHistory, PaymentHistoryStatus
from shop.product.models import Product
from user.models import UserExt

CUSTOMER_INFO_RECIPIENT_ATTR_BY_CHANNEL = {
    NotificationChannel.EMAIL: "email",
    NotificationChannel.NHN_CLOUD_SMS: "phone",
    NotificationChannel.NHN_CLOUD_KAKAO_ALIMTALK: "phone",
}


class OrderAdminSerializer(
    BaseAbstractSerializer,
    JsonSchemaSerializer,
    serializers.ModelSerializer,
):
    class SimpleUserSerializer(serializers.ModelSerializer):
        class Meta:
            model = UserExt
            read_only_fields = fields = ("id", "username", "email", "unique_id")

    class SimpleCustomerInfoSerializer(serializers.ModelSerializer):
        class Meta:
            model = CustomerInfo
            fields = ("name", "phone", "email", "organization")

    class SimplePaymentHistorySerializer(serializers.ModelSerializer):
        class Meta:
            model = PaymentHistory
            read_only_fields = fields = ("id", "imp_id", "status", "price", "created_at")

    class SimpleOrderProductRelationSerializer(serializers.ModelSerializer):
        class SimpleProductSerializer(serializers.ModelSerializer):
            class Meta:
                model = Product
                read_only_fields = fields = ("id", "name_ko", "name_en", "price", "refundable_ends_at")

        class SimpleOrderProductOptionRelationSerializer(serializers.ModelSerializer):
            option_group_name_ko = serializers.CharField(source="product_option_group.name_ko", read_only=True)
            option_group_name_en = serializers.CharField(source="product_option_group.name_en", read_only=True)
            option_name_ko = serializers.CharField(source="product_option.name_ko", read_only=True, allow_null=True)
            option_name_en = serializers.CharField(source="product_option.name_en", read_only=True, allow_null=True)

            class Meta:
                model = OrderProductOptionRelation
                read_only_fields = fields = (
                    "id",
                    "option_group_name_ko",
                    "option_group_name_en",
                    "option_name_ko",
                    "option_name_en",
                    "custom_response",
                )

        class SimpleTicketInfoSerializer(serializers.ModelSerializer):
            class Meta:
                model = TicketInfo
                fields = ("name", "phone", "email", "organization", "contribution_message")

        class SimpleTagSerializer(serializers.ModelSerializer):
            class Meta:
                model = OrderProductRelationTag
                fields = ("id", "code", "name")

        product = SimpleProductSerializer(read_only=True)
        options = SimpleOrderProductOptionRelationSerializer(many=True, read_only=True)
        ticket_info = SimpleTicketInfoSerializer(read_only=True, allow_null=True)
        tags = SimpleTagSerializer(many=True, read_only=True)

        class Meta:
            model = OrderProductRelation
            fields = ("id", "product", "status", "price", "donation_price", "options", "ticket_info", "tags")
            read_only_fields = ("id", "product", "price", "donation_price", "options", "ticket_info", "tags")

    user = SimpleUserSerializer(read_only=True)
    customer_info = SimpleCustomerInfoSerializer(required=False, allow_null=True)
    products = SimpleOrderProductRelationSerializer(many=True, read_only=True)
    payment_histories = SimplePaymentHistorySerializer(many=True, read_only=True)
    first_paid_price = serializers.IntegerField(read_only=True)
    current_paid_price = serializers.IntegerField(read_only=True)
    current_status = serializers.CharField(read_only=True)
    first_paid_at = serializers.DateTimeField(read_only=True)
    latest_imp_id = serializers.ReadOnlyField()

    class Meta:
        model = Order
        fields = COMMON_ADMIN_FIELDS + (
            "name_ko",
            "name_en",
            "user",
            "customer_info",
            "products",
            "payment_histories",
            "first_paid_price",
            "current_paid_price",
            "current_status",
            "first_paid_at",
            "latest_imp_id",
        )
        read_only_fields = ("name_ko", "name_en")

    def update(self, instance: Order, validated_data: dict) -> Order:
        customer_info_data = validated_data.pop("customer_info", None)
        order = super().update(instance, validated_data)

        if customer_info_data is not None:
            # 역방향 OneToOne 은 부재 시 `RelatedObjectDoesNotExist` 를 던지므로 getattr 로 안전 접근.
            if (existing := getattr(order, "customer_info", None)) is not None:
                for field, value in customer_info_data.items():
                    setattr(existing, field, value)
                existing.save()
            else:
                CustomerInfo.objects.create(order=order, **customer_info_data)

        return order


class OrderListAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    class CustomerSummarySerializer(serializers.ModelSerializer):
        class Meta:
            model = CustomerInfo
            fields = read_only_fields = ("name", "email")

    user = OrderAdminSerializer.SimpleUserSerializer(read_only=True)
    customer_info = CustomerSummarySerializer(read_only=True, allow_null=True)
    current_paid_price = serializers.IntegerField(read_only=True)
    current_status = serializers.CharField(read_only=True)
    first_paid_at = serializers.DateTimeField(read_only=True)
    latest_imp_id = serializers.ReadOnlyField()

    class Meta:
        model = Order
        fields = read_only_fields = COMMON_ADMIN_FIELDS + (
            "name_ko",
            "name_en",
            "user",
            "customer_info",
            "current_paid_price",
            "current_status",
            "first_paid_at",
            "latest_imp_id",
        )


class OrderExportRequestSerializer(JsonSchemaSerializer, serializers.Serializer):
    include_refunded = serializers.BooleanField(default=False)


def _option_response_context(order_product_rel: OrderProductRelation) -> dict[str, Any]:
    return {
        o_rel.product_option_group.name: (
            o_rel.custom_response
            if o_rel.product_option_group.is_custom_response
            else (o_rel.product_option.name if o_rel.product_option else "")
        )
        for o_rel in order_product_rel.options.all()
    }


_ROW_ERROR_SUMMARY = {
    "missing_variables": "비어 있는 템플릿 변수가 있는 대상이 {count}건 있습니다: {names}",
    "conflicting_variables": "합친 건들 사이에 값이 다른 템플릿 변수가 있는 대상이 {count}건 있습니다: {names}",
}


def _row_errors(rows: list[dict], field: str) -> list[ErrorDetail]:
    """첫 항목은 요약, 이후는 대상별 "수신처: 변수". code 는 attr 과 같은 이름으로 둔다."""
    code = {"missing_variables": "missing_context_variables", "conflicting_variables": "conflicting_context_variables"}[
        field
    ]
    names = sorted({name for row in rows for name in row[field]})
    summary = _ROW_ERROR_SUMMARY[field].format(count=len(rows), names=", ".join(names))
    return [
        ErrorDetail(summary, code=code),
        *(ErrorDetail(f"{row['recipient']}: {', '.join(row[field])}", code=code) for row in rows),
    ]


class OrderSendNotificationPreviewResponseSerializer(JsonSchemaSerializer, serializers.Serializer):
    class BaseRowSerializer(JsonSchemaSerializer, serializers.Serializer):
        key = serializers.CharField(help_text="excluded_keys / recipient_overrides 에 쓰는 식별자")
        merged_keys = serializers.ListField(
            child=serializers.CharField(), help_text="unique_recipient 로 합쳐진 원래 건들의 key"
        )
        recipient = serializers.CharField(allow_blank=True)
        product_name = serializers.CharField(allow_blank=True)
        status = serializers.CharField(allow_blank=True)

    class RecipientItemSerializer(BaseRowSerializer):
        context = serializers.JSONField()
        dedupe_key = serializers.CharField(allow_blank=True)
        missing_variables = serializers.ListField(child=serializers.CharField())
        conflicting_variables = serializers.ListField(
            child=serializers.CharField(), help_text="합쳐진 건들 사이에서 값이 서로 다른 템플릿 변수"
        )

    class SkippedItemSerializer(BaseRowSerializer):
        skip_code = serializers.ChoiceField(choices=SkipCode.choices)
        skip_reason = serializers.CharField()

    class BreakdownItemSerializer(JsonSchemaSerializer, serializers.Serializer):
        product_name = serializers.CharField(allow_blank=True)
        status = serializers.CharField(allow_blank=True)
        count = serializers.IntegerField()

    template_variables = serializers.ListField(child=serializers.CharField())
    recipients = RecipientItemSerializer(many=True)
    skipped = SkippedItemSerializer(many=True)
    breakdown = BreakdownItemSerializer(many=True, help_text="합치기 전 발송 대상 건수 (상품·상태별)")
    preview_token = serializers.CharField(help_text="send 에 넘기면 미리보기와 달라졌을 때 409")


class OrderSendNotificationSerializer(JsonSchemaSerializer, serializers.Serializer):
    empty_recipients_message = "발송 대상이 없습니다 (filterset 결과 0건이거나 모두 제외됨)."

    channel = serializers.ChoiceField(choices=NotificationChannel.choices)
    template_id = serializers.UUIDField()
    context_override = serializers.JSONField(required=False, default=dict)
    unique_recipient = serializers.BooleanField(
        default=False, help_text="같은 수신처는 한 건으로 합친다 (사람 단위 발송)"
    )
    first_value_variables = serializers.ListField(
        child=serializers.CharField(),
        default=list,
        help_text="합칠 때 값이 서로 달라도 첫 건의 값을 쓰기로 확인한 템플릿 변수",
    )
    excluded_keys = serializers.ListField(child=serializers.CharField(), default=list)
    recipient_overrides = serializers.DictField(
        child=serializers.CharField(), default=dict, help_text="{key: 수신처}. 저장된 참가자 정보는 바꾸지 않는다"
    )
    include_refunded = serializers.BooleanField(default=False)
    preview_token = serializers.CharField(required=False)
    test_send = serializers.BooleanField(
        default=False, help_text="첫 대상의 내용으로 운영진 본인에게만 한 건 보낸다 (preview_token 불필요)"
    )

    def validate_channel(self, value: str) -> NotificationChannel:
        return NotificationChannel(value)

    def validate(self, attrs: dict) -> dict:
        if not (t := attrs["channel"].template_class.objects.filter_active().filter(pk=attrs["template_id"]).first()):
            raise serializers.ValidationError({"template_id": "Template not found."})
        # validated_data 에 template_id (UUID) 와 template (instance) 가 공존.
        # downstream 은 template 만 사용; template_id 는 input round-trip 용으로 남김.
        return {**attrs, "template": t}

    def _get_contact(self, info: CustomerInfo | TicketInfo | None) -> str:
        return getattr(info, CUSTOMER_INFO_RECIPIENT_ATTR_BY_CHANNEL[self.validated_data["channel"]], "")

    def _get_skip_code(self, is_refunded: bool) -> SkipCode | None:
        return SkipCode.REFUNDED if is_refunded and not self.validated_data["include_refunded"] else None

    def _build_row(self, order: Order) -> RecipientRow | None:
        if not (order_product_rel := next(iter(order.active_products), None)):
            return None

        context: dict[str, Any] = {}
        if customer_info := getattr(order, "customer_info", None):
            context = _option_response_context(order_product_rel) | order.build_notification_context()
        return RecipientRow(
            key=str(order.id),
            recipient=self._get_contact(customer_info),
            context=context,
            dedupe_key=str(order.id),
            product_name=order.name,
            status=PaymentHistoryStatus(order.current_status).label,
            skip_code=self._get_skip_code(order.current_status == PaymentHistoryStatus.refunded),
        )

    @cached_property
    def _resolved(self) -> ResolvedRecipients:
        data = self.validated_data
        rows = [row for obj in self.instance if (row := self._build_row(obj)) is not None]
        for row in rows:
            row.context |= data["context_override"]
        # 조용히 무시하면 제외·주소 변경이 빠진 채로 발송된다.
        for name in ("excluded_keys", "recipient_overrides"):
            if unknown := sorted(set(data[name]) - {row.key for row in rows}):
                raise serializers.ValidationError(
                    {
                        name: [
                            ErrorDetail(f"발송 대상에 없는 key가 {len(unknown)}개 있습니다.", code="unknown_keys"),
                            *(ErrorDetail(key, code="unknown_key") for key in unknown),
                        ]
                    }
                )
        return resolve_recipients(
            rows,
            channel=data["channel"],
            template_variables=data["template"].template_variables,
            unique_recipient=data["unique_recipient"],
            first_value_variables=data["first_value_variables"],
            excluded_keys=data["excluded_keys"],
            recipient_overrides=data["recipient_overrides"],
        )

    @cached_property
    def _preview_token(self) -> str:
        template = self.validated_data["template"]
        content = [
            template.id,
            template.data,
            template.sent_from,
            [r.to_recipient() for r in self._resolved.recipients],
        ]
        return sha256(json_dumps(content, cls=DjangoJSONEncoder, sort_keys=True).encode()).hexdigest()

    def build_preview_response(self) -> OrderSendNotificationPreviewResponseSerializer:
        return OrderSendNotificationPreviewResponseSerializer(
            instance={
                "template_variables": sorted(self.validated_data["template"].template_variables),
                "recipients": self._resolved.recipients,
                "skipped": self._resolved.skipped,
                "breakdown": self._resolved.breakdown,
                "preview_token": self._preview_token,
            },
        )

    def build_rendered_html(self) -> str:
        """발송 대상 중 첫 건의 context 로 렌더한 HTML — 특정 건을 보려면 `?id=` 로 좁힌다."""
        if not (rows := self._resolved.recipients):
            raise serializers.ValidationError(self.empty_recipients_message)
        return self.validated_data["template"].build_preview_sent_to(rows[0].context).render_as_html()

    def build_send_response(self) -> serializers.Serializer:
        if not (rows := self._resolved.recipients):
            raise serializers.ValidationError(self.empty_recipients_message)
        channel: NotificationChannel = self.validated_data["channel"]
        if is_test := self.validated_data["test_send"]:
            if not (own := get_own_contact(channel, self.context["request"].user)):
                raise serializers.ValidationError({"test_send": OWN_CONTACT_MISSING_MESSAGE[channel]})
            rows = [replace(rows[0], recipient=own, dedupe_key="")]
        elif self.validated_data.get("preview_token", self._preview_token) != self._preview_token:
            raise ConflictError("미리보기 이후 발송 대상이나 내용이 바뀌었습니다. 다시 미리보기해 주세요.")
        if missing := [
            {"recipient": r.recipient, "missing_variables": r.missing_variables} for r in rows if r.missing_variables
        ]:
            raise serializers.ValidationError({"missing_context_variables": _row_errors(missing, "missing_variables")})
        if conflicting := [
            {"recipient": r.recipient, "conflicting_variables": r.conflicting_variables}
            for r in rows
            if r.conflicting_variables
        ]:
            raise serializers.ValidationError(
                {"conflicting_context_variables": _row_errors(conflicting, "conflicting_variables")}
            )

        # create_for_recipients (DB write) + history.send() (Celery dispatch on commit).
        history = channel.history_class.objects.create_for_recipients(
            template=self.validated_data["template"],
            recipients=[r.to_recipient() for r in rows],
            is_test=is_test,
        )
        history.send()
        return HISTORY_ADMIN_SERIALIZER_BY_CHANNEL[channel](
            instance=channel.history_class.objects.prefetch_sent_to_list().get(pk=history.pk)
        )


class OrderProductSendNotificationSerializer(OrderSendNotificationSerializer):
    def _build_row(self, opr: OrderProductRelation) -> RecipientRow:
        participant = opr.participant_info
        context: dict[str, Any] = {}
        if opr.order is not None and getattr(opr.order, "customer_info", None):
            context = opr.order.build_notification_context()
        context |= opr.build_notification_context(participant=participant) | _option_response_context(opr)
        return RecipientRow(
            key=str(opr.id),
            recipient=self._get_contact(participant),
            context=context,
            dedupe_key=str(opr.id),
            product_name=opr.product.name,
            status=opr.get_status_display(),
            skip_code=self._get_skip_code(opr.status == OrderProductRelation.OrderProductStatus.refunded),
        )


class OrderProductRelationTagAdminSerializer(BaseAbstractSerializer, JsonSchemaSerializer, serializers.ModelSerializer):
    assigned_count = serializers.IntegerField(read_only=True, default=0, help_text="이 태그가 붙은 주문 상품 수")

    class Meta:
        model = OrderProductRelationTag
        fields = COMMON_ADMIN_FIELDS + ("code", "name", "priority", "assigned_count")


class OrderProductRelationTagAssignResultSerializer(serializers.Serializer):
    affected = serializers.IntegerField()
