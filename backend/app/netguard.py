"""Hosts that tenants enter (IMAP, webhooks) must be public, so that nobody reaches the internal network through us."""
import ipaddress, os, socket
from .providers.errors import ProviderError

ALLOW_PRIVATE = os.environ.get("PORTAGE_ALLOW_PRIVATE_HOSTS", "") == "1"


def public_ip(host: str, port: int) -> str:
    try: infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError): raise ProviderError("network_failure", "The host name was not found.")
    for i in infos:
        if not ALLOW_PRIVATE and not ipaddress.ip_address(i[4][0].split("%")[0]).is_global:
            raise ProviderError("invalid_metadata", "The host is on a private network, this is not allowed.")
    return infos[0][4][0]
