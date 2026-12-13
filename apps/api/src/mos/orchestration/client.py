"""The Temporal client for this process (Temporal docs, "Temporal Client - Python SDK",
read 2026-12-13: https://docs.temporal.io/develop/python/client/temporal-client)."""

from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter

from mos.core.config import Settings


async def connect(settings: Settings) -> Client:
    """Temporal Cloud takes the namespace endpoint, ``<namespace>.<account>`` as the
    namespace, an API key and TLS. Workflow inputs and results are Pydantic models."""
    api_key = settings.temporal_api_key.get_secret_value() if settings.temporal_api_key else None
    tls = settings.temporal_tls if settings.temporal_tls is not None else api_key is not None
    if settings.environment in {"staging", "production"} and not tls:
        raise ValueError("Temporal must be reached over TLS in staging and production")
    return await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
        api_key=api_key,
        tls=tls,
        data_converter=pydantic_data_converter,
    )
