from logging import getLogger

from django.db import IntegrityError
from drf_standardized_errors.handler import ExceptionHandler
from opentelemetry import trace
from opentelemetry.trace import StatusCode
from rest_framework import exceptions, status
from rest_framework.response import Response

logger = getLogger(__name__)

UNIQUE_VIOLATION = "23505"
EXCLUSION_VIOLATION = "23P01"
CHECK_VIOLATION = "23514"

CHECK_VIOLATION_MESSAGE = "입력값이 데이터 제약 조건을 위반했습니다."


class ConflictError(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "이미 있는 데이터와 충돌합니다."
    default_code = "conflict"


class DBConstraintExceptionHandler(ExceptionHandler):
    def convert_known_exceptions(self, exc: Exception) -> Exception:
        if isinstance(exc, IntegrityError) and (converted := self._convert_integrity_error(exc)) is not None:
            logger.warning("DB constraint violation: %s", exc)
            return converted
        return super().convert_known_exceptions(exc)

    def report_exception(self, exc: exceptions.APIException, response: Response) -> None:
        if not getattr(exc, "report_as_server_error", True):
            # 의도된 5xx 라 Slack·Sentry·트레이스 에러 알림 제외 (_has_been_logged 는 Django 내부 플래그).
            response._has_been_logged = True  # type: ignore[attr-defined]
            trace.get_current_span().set_status(StatusCode.OK)
            return
        super().report_exception(exc, response)

    @staticmethod
    def _convert_integrity_error(exc: IntegrityError) -> exceptions.APIException | None:
        sqlstate = getattr(exc.__cause__, "sqlstate", None)
        if sqlstate in (UNIQUE_VIOLATION, EXCLUSION_VIOLATION):
            return ConflictError()
        if sqlstate == CHECK_VIOLATION:
            return exceptions.ValidationError(CHECK_VIOLATION_MESSAGE)
        return None
