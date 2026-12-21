"""Which network addresses an outbound call may reach (SSRF guard).

Shared by research page fetches (``mos.research.fetch``) and connectors that call a host a
person named (a self-hosted Mastodon server): only globally routable unicast addresses,
including the IPv4 address inside IPv4-mapped, 6to4 and NAT64 IPv6 addresses.
"""

import ipaddress

NAT64 = ipaddress.ip_network("64:ff9b::/96")


def is_public(address: str) -> bool:
    """True only for globally routable unicast addresses, including the IPv4 address inside
    IPv4-mapped, 6to4 and NAT64 IPv6 addresses."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public(str(ip.ipv4_mapped))
        if ip.sixtofour is not None:
            return is_public(str(ip.sixtofour))
        if ip.teredo is not None:
            return False
        if ip in NAT64:
            return is_public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
    return ip.is_global and not ip.is_multicast
