"""Model providers. Each one maps the gateway request to its SDK and maps every failure to
``ProviderUnavailableError`` (try the next route) or ``ProviderRejectedError`` (stop)."""
