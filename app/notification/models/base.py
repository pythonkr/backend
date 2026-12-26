from enum import StrEnum, auto
from json import loads as json_loads
from logging import getLogger
from traceback import format_exc
from typing import TYPE_CHECKING, Any, ClassVar, Generic, NotRequired, Self, TypedDict, TypeVar
from uuid import uuid4

from core.const.system import SYSTEM_USERNAME
from core.external_apis.__interface__ import NotificationServiceInterface, SendParameters
from core.models import BaseAbstractModel, BaseAbstractModelQuerySet
from django.db import models, transaction
from django.template import Context, Template
from django.template.base import VariableNode
from django.template.loader import get_template
from django.utils import timezone

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

slack_logger = getLogger("slack_logger")


class UnhandledVariableHandling(StrEnum):
    RAISE = auto()
    RANDOM = auto()
    SHOW_AS_TEMPLATE_VAR = auto()
    REMOVE = auto()


class NotificationStatus(models.TextChoices):
    CREATED = "CREATED"
    SENDING = "SENDING"
    SENT = "SENT"
    FAILED = "FAILED"


def status_fields(status: NotificationStatus, **fields: object) -> dict[str, object]:
    # queryset.update() 는 updated_at 을 바꾸지 않아 직접 넣는다.
    return {"status": status, "updated_at": timezone.now(), **fields}


class Recipient(TypedDict):
    recipient: str
    context: NotRequired[dict[str, Any]]
    dedupe_key: NotRequired[str]


def _walk_strings(value: Any, fn: Any) -> Any:
    # JSON 트리 안의 string node에만 fn을 적용. dict key와 non-string scalar는 그대로 보존.
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, dict):
        return {k: _walk_strings(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk_strings(v, fn) for v in value]
    return value


class NotificationTemplateBase(BaseAbstractModel):
    variable_start: ClassVar[str] = "{{"
    variable_end: ClassVar[str] = "}}"
    html_template_name: ClassVar[str]
    required_data_keys: ClassVar[tuple[str, ...]] = ()

    choices_meta_schema: ClassVar[dict] = {
        "code": {"label": "코드", "type": "string", "filter": "search"},
        "sent_from": {"label": "발신", "type": "string", "filter": "select"},
        "description": {"label": "설명", "type": "string", "filter": "search"},
    }

    code = models.CharField(max_length=128)
    title = models.CharField(max_length=256, db_index=True)
    description = models.TextField(null=True, blank=True)
    data = models.TextField()

    # 에디터(예: @react-email/renderer)가 다루는 source-of-truth.
    # 발송 경로는 data만 사용하며, 에디터가 저장 시점에 컴파일된 결과를 data에 기록.
    editor_source = models.TextField(null=True, blank=True)

    # Email: from address, SMS: 발신번호, Kakao: sender key
    sent_from = models.CharField(max_length=256)

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(
                fields=["code"],
                condition=models.Q(deleted_at__isnull=True),
                name="uq_%(app_label)s_%(class)s_code",
            ),
            models.UniqueConstraint(
                fields=["code", "title"],
                condition=models.Q(deleted_at__isnull=True),
                name="uq_%(app_label)s_%(class)s_code_title",
            ),
        ]

    def __str__(self) -> str:
        return f"[{self.code}] {self.title}"

    def _choice_meta_fields(self) -> dict:
        return {
            "code": self.code,
            "sent_from": self.sent_from,
            "description": self.description,
        }

    @classmethod
    def _to_dtl(cls, source: str) -> str:
        return source

    @classmethod
    def _extract_root_variables(cls, source: str) -> set[str]:
        roots: set[str] = set()
        for node in Template(cls._to_dtl(source)).nodelist.get_nodes_by_type(VariableNode):
            var = node.filter_expression.var
            if not hasattr(var, "literal") or var.literal is not None:
                continue
            roots.add(str(var.var).split(".", 1)[0])
        return roots

    @property
    def template_variables(self) -> set[str]:
        # template_data를 JSON 트리로 파싱한 뒤 모든 string value에서 변수를 수집해 union.
        # template_data가 유효한 JSON이 아니면 단일 문자열로 처리.
        try:
            parsed = json_loads(self.data)
        except ValueError:
            return type(self)._extract_root_variables(self.data)

        all_vars: set[str] = set()

        def collect(s: str) -> str:
            all_vars.update(type(self)._extract_root_variables(s))
            return s

        _walk_strings(parsed, collect)
        return all_vars

    def build_preview_sent_to(self, context: dict[str, Any]) -> "NotificationHistorySentToBase":
        # admin 미리보기용 transient (unsaved) 객체 — 발송 path와 동일한 SentTo.render 경로 사용.
        # template→history reverse relation에서 채널의 History 클래스 동적 dispatch.
        history_class: type[NotificationHistoryBase] = type(self)._meta.get_field("histories").related_model
        history = history_class(template=self, template_data=self.data, sent_from=self.sent_from)
        return history.sent_to_class(history=history, context=context)


THistory = TypeVar("THistory", bound="NotificationHistoryBase")
TTemplate = TypeVar("TTemplate", bound=NotificationTemplateBase)


def _sent_to_summary_annotation_name(status: NotificationStatus) -> str:
    return f"sent_to_count_{status.value.lower()}"


class NotificationHistoryQuerySet(BaseAbstractModelQuerySet, Generic[THistory, TTemplate]):
    def with_sent_to_status_summary(self) -> Self:
        # 상태별 conditional aggregation — sent_to_list를 통째로 prefetch 하지 않고 요약만 얻는다.
        return self.annotate(
            **{
                _sent_to_summary_annotation_name(status): models.Count(
                    "sent_to_list", filter=models.Q(sent_to_list__status=status)
                )
                for status in NotificationStatus
            }
        )

    def with_recipient_summary(self) -> Self:
        first_recipient = (
            self.model.sent_to_class.objects.filter(history=models.OuterRef("pk"))
            .order_by("created_at", "pk")
            .values("recipient")[:1]
        )
        return self.annotate(first_recipient=models.Subquery(first_recipient))

    def prefetch_sent_to_list(self) -> Self:
        sent_to_qs = self.model.sent_to_class.objects.select_related_with_user()
        return self.prefetch_related(models.Prefetch("sent_to_list", queryset=sent_to_qs))

    @transaction.atomic
    def create_for_recipients(
        self, *, template: TTemplate, recipients: list[Recipient], is_test: bool = False
    ) -> THistory:
        # template은 항상 필수. templateless 발송 시 호출자가 unsaved 인스턴스를 구성해 전달.
        # 저장된 template만 FK로 연결, snapshot은 template.data/sent_from에서 추출.
        if not template.data or not template.sent_from:
            raise ValueError("template.data와 template.sent_from이 모두 필요합니다.")

        history: THistory = self.create(
            # unsaved (transient) template은 FK로 연결하지 않음 — id가 default uuid4로 채워지므로 _state.adding으로 판별.
            template=None if template._state.adding else template,
            template_data=template.data,
            sent_from=template.sent_from,
            is_test=is_test,
        )

        sent_to_class = self.model.sent_to_class
        sent_to_class.objects.bulk_create([sent_to_class(history=history, **r) for r in recipients])
        return history


class NotificationHistoryBase(BaseAbstractModel):
    client: ClassVar[NotificationServiceInterface]

    template_class: ClassVar[type[NotificationTemplateBase]]
    sent_to_class: ClassVar[type["NotificationHistorySentToBase"]]
    template_data = models.TextField()
    sent_from = models.CharField(max_length=256)
    is_test = models.BooleanField(default=False, help_text="운영진 본인에게 보낸 시험 발송")

    sent_to_list: "RelatedManager[NotificationHistorySentToBase]"

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"{self.template_code or '-'} by {self.created_by}"

    @property
    def template_code(self) -> str:
        return self.template.code if self.template_id else ""

    @property
    def is_automatic(self) -> bool:
        return self.created_by_id is None or self.created_by.username == SYSTEM_USERNAME

    @property
    def sent_to_status_summary(self) -> dict[str, int]:
        # with_sent_to_status_summary() annotation이 있으면 그대로 사용 (list 엔드포인트),
        # prefetch된 sent_to_list가 있으면 in-memory 집계, 둘 다 없으면 GROUP BY 한 번으로 카운트.
        if all(hasattr(self, _sent_to_summary_annotation_name(status)) for status in NotificationStatus):
            return {
                status.value.lower(): getattr(self, _sent_to_summary_annotation_name(status))
                for status in NotificationStatus
            }

        prefetched = getattr(self, "_prefetched_objects_cache", {})
        if "sent_to_list" in prefetched:
            counts: dict[str, int] = {}
            for s in self.sent_to_list.all():
                counts[s.status] = counts.get(s.status, 0) + 1
        else:
            counts = dict(self.sent_to_list.values("status").annotate(n=models.Count("*")).values_list("status", "n"))
        return {status.value.lower(): counts.get(status.value, 0) for status in NotificationStatus}

    def _dispatch(self, ids: list[Any]) -> None:
        from notification.tasks import send_notification_to_recipient

        label = type(self).sent_to_class._meta.label_lower
        transaction.on_commit(lambda: [send_notification_to_recipient.delay(label, sid) for sid in ids])

    def send(self) -> None:
        self._dispatch(list(self.sent_to_list.values_list("id", flat=True)))

    @transaction.atomic
    def retry(self, statuses: list[NotificationStatus], sent_to_id: str | None = None) -> None:
        # 대기 상태로 먼저 돌려 둬야 처리되기 전에 다시 눌러도 같은 건이 또 잡히지 않는다.
        qs = self.sent_to_list.select_for_update().filter(status__in=statuses)
        if sent_to_id is not None:
            qs = qs.filter(pk=sent_to_id)
        if ids := list(qs.values_list("id", flat=True)):
            type(self).sent_to_class.objects.filter(pk__in=ids).update(**status_fields(NotificationStatus.CREATED))
            self._dispatch(ids)


class NotificationHistorySentToBase(BaseAbstractModel):
    history: models.ForeignKey[NotificationHistoryBase]

    recipient = models.CharField(max_length=256)
    # null 이 아닌 "" 기본값 — 안 쓰는 발송은 (history, recipient) 중복 방지가 그대로 유지된다.
    dedupe_key = models.CharField(max_length=64, blank=True, default="")
    context = models.JSONField(default=dict)
    status = models.CharField(
        max_length=16,
        choices=NotificationStatus.choices,
        default=NotificationStatus.CREATED,
        db_index=True,
    )
    failure_reason = models.TextField(null=True, blank=True)

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(
                fields=["history", "recipient", "dedupe_key"],
                condition=models.Q(deleted_at__isnull=True),
                name="uq_%(app_label)s_%(class)s_history_recipient",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.recipient} ({self.get_status_display()})"

    def _parsed_template_data(self) -> dict[str, Any]:
        # render 결과가 그대로 채널 payload가 되므로 JSON object가 아니면 여기서 fail-fast.
        # (평문/HTML이 저장된 경우 Django template context나 채널 client에서 TypeError로 뒤늦게 터진다.)
        try:
            parsed = json_loads(self.history.template_data)
        except ValueError:
            parsed = None

        if not isinstance(parsed, dict):
            raise ValueError(
                f"Notification (template_code={self.history.template_code or '-'}) has invalid template_data: "
                f"expected a JSON object, got {type(parsed).__name__ if parsed is not None else 'non-JSON text'}.",
            )
        return parsed

    def _required_template_variables(self, payload: Any) -> set[str]:
        template_class = self.history.template_class
        all_vars: set[str] = set()
        _walk_strings(payload, lambda s: all_vars.update(template_class._extract_root_variables(s)) or s)
        return all_vars

    def assert_context_complete(self) -> None:
        # render()를 거치지 않는 채널(예: Kakao templateParameter)에서도 외부 호출 전에 fail-fast 보장.
        missing = self._required_template_variables(self._parsed_template_data()) - self.context.keys()
        if missing:
            raise ValueError(
                f"Notification (template_code={self.history.template_code or '-'}) rendered "
                f"without required context variables: {sorted(missing)}",
            )

    def render(
        self,
        undef_var: UnhandledVariableHandling = UnhandledVariableHandling.RAISE,
        *,
        autoescape: bool = False,
    ) -> dict[str, Any]:
        # template_data를 JSON으로 먼저 파싱한 뒤 string value에만 Django Template을 적용 →
        # context가 JSON-special char(`"`, `\`, 줄바꿈 등)를 포함해도 결과 JSON 구조가 깨지지 않음.
        # autoescape 기본 False — 외부 채널(SMS, Kakao templateParameter)은 raw text 기대.
        # HTML 로 출력하는 경로는 반드시 autoescape=True (render_as_html 참고).
        template_class = self.history.template_class
        payload = self._parsed_template_data()

        rendered_context = dict(self.context)
        missing = self._required_template_variables(payload) - rendered_context.keys()

        if missing and undef_var is UnhandledVariableHandling.RAISE:
            raise ValueError(
                f"Notification (template_code={self.history.template_code or '-'}) rendered "
                f"without required context variables: {sorted(missing)}",
            )

        for key in missing:
            match undef_var:
                case UnhandledVariableHandling.SHOW_AS_TEMPLATE_VAR:
                    rendered_context[key] = f"{template_class.variable_start} {key} {template_class.variable_end}"
                case UnhandledVariableHandling.RANDOM:
                    rendered_context[key] = f"RandomValue-{uuid4().hex[:8]}"
                case UnhandledVariableHandling.REMOVE:
                    rendered_context[key] = ""

        ctx = Context(rendered_context, autoescape=autoescape)
        return _walk_strings(payload, lambda s: Template(template_class._to_dtl(s)).render(ctx))

    def render_as_html(self, undef_var: UnhandledVariableHandling = UnhandledVariableHandling.RANDOM) -> str:
        # autoescape=True 필수 — Template.render() 결과는 SafeString 이라 바깥 HTML 템플릿이 재이스케이프하지 않는다.
        # 여기서 escape 하지 않으면 구매자가 입력한 이름/소속이 admin 브라우저에서 그대로 실행된다.
        header = {
            "from_": self.history.sent_from,
            "send_to": self.recipient,
            "sent_at": self.history.created_at or timezone.now(),
        }
        return get_template(self.history.template_class.html_template_name).render(
            self.render(undef_var=undef_var, autoescape=True) | header,
        )

    @property
    def payload(self) -> dict[str, Any]:
        # 채널별 외부 API에 보낼 payload — 기본은 snapshot template + context를 render한 결과.
        # Kakao처럼 raw context를 그대로 넘겨야 하면 subclass에서 override.
        return self.render()

    def build_send_parameters(self) -> SendParameters:
        return SendParameters(
            payload=self.payload,
            send_to=self.recipient,
            template_code=self.history.template_code,
            sent_from=self.history.sent_from,
        )

    def send(self, force: bool = False) -> None:
        # 상태 확인과 SENDING 전환을 한 번에 해야 같은 건을 받은 두 워커가 모두 보내지 않는다.
        # force 는 배포 전에 큐에 들어간 작업용이다 — 이제 재시도는 상태를 대기로 돌려 보낸다.
        claim = type(self).objects.filter(pk=self.pk)
        if not force:
            claim = claim.filter(status__in=(NotificationStatus.CREATED, NotificationStatus.FAILED))
        if not claim.update(**status_fields(NotificationStatus.SENDING, failure_reason=None)):
            return

        try:
            self.history.client.send_message(data=self.build_send_parameters())
        except Exception:
            self._save_status(NotificationStatus.FAILED, failure_reason=format_exc())
            slack_logger.exception(
                "Notification send failed: history_id=%s template_code=%s recipient=%s",
                self.history.id,
                self.history.template_code,
                self.recipient,
            )
            raise

        self._save_status(NotificationStatus.SENT)

    def _save_status(self, status: NotificationStatus, **fields: object) -> None:
        values = status_fields(status, **fields)
        for name, value in values.items():
            setattr(self, name, value)
        self.save(update_fields=list(values))
