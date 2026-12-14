"""Agent definitions (AGENT_ARCHITECTURE.md §3, backlog 2.3.1, ADR-020).

An agent is a reviewed, versioned YAML file plus typed input and output contracts. A
published version never changes (``definitions/registry.lock.json``); a prompt, contract or
limit change is a new version. Agents hold no credentials and no side-effect tools: the
tool catalogue is read-only and every action type is prohibited unless a workflow submits
it to the Action Gateway.
"""
