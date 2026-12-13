"""Domain events written in the same transaction as the change they describe (transactional
outbox, ORCHESTRATION_DESIGN.md §2, API_SPECIFICATION.md §3). ``relay`` hands pending events
to a delivery function and marks them; nothing here talks to anything outside the database."""
