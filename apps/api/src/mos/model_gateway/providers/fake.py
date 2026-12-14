"""A deterministic provider for local development and CI. Refused in staging and
production (see ``build_gateway``). It answers with a digest of the request, so tests can
tell answers apart without any network or cost. Given an output schema, it answers with the
smallest JSON instance of the schema it can build."""

import hashlib
import json
from typing import Any

from mos.model_gateway.types import Completion, ModelRequest, Route, ToolCall, Usage

_FORMATS = {
    "date": "2026-01-01",
    "date-time": "2026-01-01T00:00:00Z",
    "time": "00:00:00Z",
    "email": "fake@example.test",
    "uri": "https://example.test/",
    "uuid": "00000000-0000-0000-0000-000000000000",
}


class FakeProvider:
    name = "fake"

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        prompt = request.system + "".join(f"\n{m.role}: {m.text}" for m in request.messages)
        prompt += "".join(r.content for m in request.messages for r in m.tool_results)
        digest = hashlib.sha256(prompt.encode()).hexdigest()[:12]
        if request.tools and not any(m.tool_results for m in request.messages):
            # Calls the first tool once, with the smallest valid arguments, then answers.
            tool = request.tools[0]
            call = ToolCall(
                f"fake-{digest}", tool.name, example(tool.input_schema, tool.input_schema)
            )
            return Completion(
                text="",
                stop_reason="tool_use",
                usage=Usage(input_tokens=max(1, len(prompt) // 4), output_tokens=10),
                model=route.model,
                provider_request_id=f"fake-{digest}",
                tool_calls=(call,),
            )
        if request.output_schema is not None:
            text = json.dumps(example(request.output_schema, request.output_schema))
        else:
            last = request.messages[-1].text[:200] if request.messages else ""
            text = f"[fake {route.model} {digest}] {last}"
        return Completion(
            text=text,
            stop_reason="end_turn",
            # Roughly four characters per token, so usage is plausible and repeatable.
            usage=Usage(
                input_tokens=max(1, len(prompt) // 4), output_tokens=max(1, len(text) // 4)
            ),
            model=route.model,
            provider_request_id=f"fake-{digest}",
        )


def example(schema: dict[str, Any], root: dict[str, Any]) -> Any:
    """The smallest value that satisfies common JSON Schema keywords, or the schema's
    first example when it gives one."""
    if "$ref" in schema:
        name = str(schema["$ref"]).rsplit("/", 1)[-1]
        return example(root.get("$defs", {}).get(name, {}), root)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    if schema.get("examples"):
        # A pattern can't be satisfied generically; a schema that has one gives an example.
        return schema["examples"][0]
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            return example(schema[key][0], root)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = kind[0] if kind else None
    if kind == "object":
        props = schema.get("properties", {})
        return {k: example(props[k], root) for k in schema.get("required", []) if k in props}
    if kind == "array":
        count = int(schema.get("minItems", 0))
        return [example(schema.get("items", {}), root) for _ in range(count)]
    if kind == "string":
        value = _FORMATS.get(str(schema.get("format")), "fake")
        value = value.ljust(int(schema.get("minLength", 0)), "x")
        return value[: int(schema["maxLength"])] if "maxLength" in schema else value
    if kind in ("integer", "number"):
        return _number(schema)
    if kind == "boolean":
        return False
    return None


def _number(schema: dict[str, Any]) -> Any:
    if "minimum" in schema:
        return schema["minimum"]
    if "exclusiveMinimum" in schema:
        return schema["exclusiveMinimum"] + 1
    if "maximum" in schema and schema["maximum"] < 0:
        return schema["maximum"]
    if "exclusiveMaximum" in schema and schema["exclusiveMaximum"] <= 0:
        return schema["exclusiveMaximum"] - 1
    return 0
