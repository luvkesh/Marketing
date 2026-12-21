"""Test doubles for external services. Each one is used only by tests and says what it fakes."""

from typing import Any

from mos.core.malware import ScanError, ScanResult
from mos.knowledge.embeddings import EmbeddingError, LocalHashingEmbedder

# The EICAR anti-malware test file, assembled at runtime so this source file itself does
# not trip scanners on developer machines.
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!" + b"$H+H*"


class ScriptedScanner:
    """Stands in for clamd: flags the EICAR test string, or fails on demand."""

    def __init__(self) -> None:
        self.down = False

    async def scan(self, data: bytes) -> ScanResult:
        if self.down:
            raise ScanError("clamd unavailable: test")
        if EICAR in data:
            return ScanResult("infected", "clamd", "Eicar-Test-Signature")
        return ScanResult("clean", "clamd")


class SwitchableEmbedder(LocalHashingEmbedder):
    """The local hashing embedder, with an outage switch."""

    def __init__(self) -> None:
        self.down = False

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.down:
            raise EmbeddingError("provider unavailable: test")
        return await super().embed_documents(texts)


# The content critic's review of work it would publish as it is (strict for the AI team's work).
CRITIC_PASS: dict[str, Any] = {
    "verdict": "pass",
    "score": 94,
    "strengths": ["Clear and warm"],
    "issues": [],
    "confidence": "high",
}
