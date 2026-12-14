"""Domain events written in the same transaction as the change they describe (transactional
outbox, ORCHESTRATION_DESIGN.md §2, API_SPECIFICATION.md §3). A relay publishes them later;
nothing here talks to anything outside the database."""
