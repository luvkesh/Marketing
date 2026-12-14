"""Durable workflows on Temporal (ADR-003, ORCHESTRATION_DESIGN.md).

Workflow code only orchestrates; every read or write happens in an activity, through the
same module services the API uses. Workers run in pools, one task queue each, so slow or
rate-limited work (platform connectors, models) cannot starve the rest.
"""
