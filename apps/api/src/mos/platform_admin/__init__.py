"""Platform admin (backlog 1.7.1): the operator's view across organizations.

Reached only through the admin API (``/admin/v1``), with tokens for the admin audience
from allow-listed subjects who signed in with a second factor, and run as its own database
role (``mos_platform``). Organization members never reach it, whatever their role.
"""
