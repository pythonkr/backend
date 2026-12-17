import json
from dataclasses import dataclass
from typing import Any, ClassVar

from django.urls import reverse
from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match
from rest_framework.renderers import JSONRenderer
from rest_framework.test import APIClient


def to_json(data) -> dict | list:
    """DRF serializer.data → JSON round-trip 결과. response.json() 과 동일한 형식 비교용.

    `.data` 가 raw datetime / UUID / 등 native 값을 들고 있을 때 JSONRenderer 가 string 직렬화 적용한 결과.
    """
    return json.loads(JSONRenderer().render(data))


def _openapi_to_json_schema(node: Any) -> Any:
    """OpenAPI 3.0 의 `nullable` 을 JSON Schema 표현으로 변환.

    format 은 검증하지 않아 `oneOf: [uri, 빈 문자열]` 에 빈 값이 둘 다 맞으므로 oneOf 는 anyOf 로 완화한다.
    """
    if isinstance(node, list):
        return [_openapi_to_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    converted = {"anyOf" if k == "oneOf" else k: _openapi_to_json_schema(v) for k, v in node.items() if k != "nullable"}
    return {"anyOf": [converted, {"type": "null"}]} if node.get("nullable") is True else converted


def assert_matches_openapi(response, path: str) -> None:
    """실제 응답 본문이 OpenAPI 문서의 선언과 맞는지 검증. `path` 는 문서에 나오는 경로 템플릿."""
    spec = APIClient().get("/api/schema/v1/", HTTP_ACCEPT="application/json").json()
    operation = spec["paths"][path][response.request["REQUEST_METHOD"].lower()]
    schema = operation["responses"][str(response.status_code)]["content"]["application/json"]["schema"]
    validator = Draft202012Validator(_openapi_to_json_schema({**schema, "components": spec["components"]}))
    if error := best_match(validator.iter_errors(response.json())):
        raise AssertionError(f"{error.json_path}: {error.message}")


@dataclass
class ModelApiFixture:
    """ViewSet 기본 CRUD URL + HTTP method dispatch 헬퍼. 서브클래스에서 `name` 으로 router basename 지정.

    사용:
        class OrdersApi(ModelApiFixture):
            name = "v1:orders"

        api = OrdersApi(http_client=customer_client)
        response = api.list()
        response = api.retrieve(order.id)
    """

    http_client: APIClient
    name: ClassVar[str] = ""

    def list(self, params=None):
        return self.http_client.get(reverse(f"{self.name}-list"), params)

    def create(self, data=None):
        return self.http_client.post(reverse(f"{self.name}-list"), data, format="json")

    def retrieve(self, pk, params=None):
        return self.http_client.get(reverse(f"{self.name}-detail", args=(pk,)), params)

    def update(self, pk, data=None):
        return self.http_client.patch(reverse(f"{self.name}-detail", args=(pk,)), data, format="json")

    def delete(self, pk):
        return self.http_client.delete(reverse(f"{self.name}-detail", args=(pk,)))


def errors_payload(errors: dict | list) -> dict | list:
    """DRF `serializer.errors` / `ValidationError.detail` 을 plain dict / list 로 변환.

    `ErrorDetail` 은 `str` subclass 라 `__eq__` 가 string 만 비교 — code 변경이 dict equality 로 잡히지 않는다.
    본 헬퍼로 `{detail, code}` 평탄화 후 비교하면 message + code 둘 다 catch.
    """

    def _err(e) -> dict:
        return {"detail": str(e), "code": e.code}

    if isinstance(errors, list):
        return [_err(e) for e in errors]
    return {k: [_err(e) for e in v] for k, v in errors.items()}


def pk_does_not_exist_error(pk) -> dict:
    """`PrimaryKeyRelatedField` 의 `does_not_exist` 에러 페이로드 — queryset 필터 boundary 테스트용."""
    return {"detail": f'유효하지 않은 pk "{pk}" - 객체가 존재하지 않습니다.', "code": "does_not_exist"}
