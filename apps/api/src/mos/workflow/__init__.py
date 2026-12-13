"""Business state of workflows and tasks (ORCHESTRATION_DESIGN.md §2 and §3, backlog 2.2.2).

Temporal holds execution state; these tables hold the state people and reports see. Every
change goes through ``service.transition``, which checks the state machine and its guards
and writes the change, an audit event and an outbox event in one transaction.
"""
