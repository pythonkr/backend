import logging
import os
from typing import Literal

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.celery import CeleryInstrumentor
from opentelemetry.instrumentation.django import DjangoInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

RoleType = Literal["api", "worker"]
logger = logging.getLogger(__name__)

_configured = False

# SDK 기본 버킷(0~10000)은 ms 기준이라 초 단위 DB 지연이 한 칸에 몰림 — semconv 권장 경계로 지정.
_DB_DURATION_VIEW = View(
    instrument_name="db.client.operation.duration",
    aggregation=ExplicitBucketHistogramAggregation([0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1, 5, 10]),
)


def _flag(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _get_otlp_endpoint() -> str | None:
    return os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") or os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")


def configure_opentelemetry(role: RoleType) -> None:
    global _configured
    if _configured or _flag("OTEL_SDK_DISABLED", False) or not _get_otlp_endpoint():
        return
    _configured = True

    try:
        resource = Resource.create(
            {
                "service.name": os.environ.get("OTEL_SERVICE_NAME", f"pyconkr-{role}"),
                "service.namespace": "pyconkr",
                "pyconkr.process_role": role,
                "service.version": os.environ.get("DEPLOYMENT_RELEASE_VERSION", "unknown"),
                "deployment.environment": os.environ.get("API_STAGE", "unknown"),
            }
        )

        if _flag("OTEL_TRACES_ENABLED", True):
            provider = TracerProvider(resource=resource)
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
            trace.set_tracer_provider(provider)
        if _flag("OTEL_METRICS_ENABLED", True):
            metrics.set_meter_provider(
                MeterProvider(
                    resource=resource,
                    metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())],
                    views=[_DB_DURATION_VIEW],
                )
            )
        DjangoInstrumentor().instrument()
        PsycopgInstrumentor().instrument()
        CeleryInstrumentor().instrument()
        RedisInstrumentor().instrument()
        HTTPXClientInstrumentor().instrument()
        RequestsInstrumentor().instrument()

        logger.info("OpenTelemetry configured (role=%s)", role)
    except Exception:
        logger.exception("OpenTelemetry 초기화 실패 — 계측 없이 계속 진행")
