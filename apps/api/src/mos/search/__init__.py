"""Entity search for the command palette (backlog 1.3.3).

Reads one brand's records across domain modules, by name, inside the caller's RLS scope.
It sits beside ``mos.agent_context`` (one layer above the domain modules) and changes
nothing.
"""
