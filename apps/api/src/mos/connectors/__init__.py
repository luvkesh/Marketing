"""Connector SDK (backlog 2.5.1) and platform connectors.

A connector talks to one platform. It never holds long-lived credentials, never decides
whether an action may run, and executes only an ``ApprovedAction`` that the Action Gateway
issued (CLAUDE.md constraint 2). Each platform connector has a README with the official
documentation it was built from and the date it was read (constraint 14).
"""
