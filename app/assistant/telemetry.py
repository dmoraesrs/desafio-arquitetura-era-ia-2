"""Traces da aplicação, exportados por OTLP/HTTP para o OpenTelemetry Collector.

Política de captura de conteúdo (ADR 0005), decidida aqui e só aqui, pelo APP_ENV:
- production: nenhum conteúdo (pergunta, mensagens enviadas ao modelo, resposta) vai para o trace;
- development: a pergunta, as mensagens enviadas ao modelo e a resposta vão, já redigidas.
O Collector redige de novo antes de exportar: é a última barreira, não a única.
"""

import json
import re

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from . import config

CAPTURE_CONTENT = config.APP_ENV == "development"

_CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
_SALARY = re.compile(r"(?i)(sal(?:ário|ario|ary)\W{0,6})R?\$?\s?[\d.]+,\d{2}")


def setup() -> None:
    resource = Resource.create({"service.name": config.OTEL_SERVICE_NAME,
                                "deployment.environment.name": config.APP_ENV})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=f"{config.OTEL_EXPORTER_OTLP_ENDPOINT}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


def redact(text: str) -> str:
    """Remove CPF e salário de um texto antes de ele ir para a telemetria."""
    return _SALARY.sub(r"\1[SALÁRIO REDIGIDO]", _CPF.sub("[CPF REDIGIDO]", text))


def capture(span, key: str, value) -> None:
    """Grava conteúdo no span só quando o ambiente permite, sempre redigido."""
    if not CAPTURE_CONTENT:
        return
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    span.set_attribute(key, redact(text))


tracer = trace.get_tracer("assistant")
