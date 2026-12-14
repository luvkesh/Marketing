"""Model gateway (ADR-005, backlog E2.1): one interface to text models with routing,
fallback across providers and an exact cost ledger. Agents call ``Gateway.generate``; no
other module talks to a model provider."""
