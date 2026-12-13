"""Integration accounts: connecting a brand to a platform, revoking it, and the connector
worker path that executes allowed actions (backlog 2.5.x).

Connect and revoke are Action Gateway actions (CLAUDE.md constraint 2), and the worker
path here is the only caller of a connector's ``execute``.
"""
