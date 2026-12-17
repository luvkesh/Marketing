"""First-party orders and conversions, and later their attribution (backlog E7.6, OD-19).

Brands send them by a signed server-to-server API (a key per brand, sealed in the vault)
or in a file; each is counted once by its external id. Other modules read them through
``mos.commerce.api``.
"""
