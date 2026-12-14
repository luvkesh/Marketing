"""A deterministic provider for local development and CI. Refused in staging and
production (see ``build_gateway``). It answers with a digest of the request, so tests can
tell answers apart without any network or cost."""

import hashlib

from mos.model_gateway.types import Completion, ModelRequest, Route, Usage


class FakeProvider:
    name = "fake"

    async def complete(self, route: Route, request: ModelRequest) -> Completion:
        prompt = request.system + "".join(f"\n{m.role}: {m.text}" for m in request.messages)
        digest = hashlib.sha256(prompt.encode()).hexdigest()[:12]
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
