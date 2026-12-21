"""Broker name checking that does not depend on OpenSSL's common-name fallback.

Anycubic's international MQTT broker presents a certificate for
``*.anycubic.com`` with no subjectAltName: the name is only in the subject's
common name. OpenSSL 3 still falls back to the common name when there is no
subjectAltName; OpenSSL 4 does not, so ``check_hostname`` refuses the broker
there ("Hostname mismatch") however ``hostname_checks_common_name`` is set.

So the context lets OpenSSL verify the chain (against Anycubic's own root only)
and this module checks the name itself, right after the handshake, with the
rules RFC 6125 gives: the DNS names in subjectAltName when there are any, else
the common name; a wildcard only as the whole leftmost label, matching exactly
one label. The result is the same on every OpenSSL.
"""

from __future__ import annotations

import ipaddress
import ssl
from typing import Any


def _is_ip_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _dns_name_matches(pattern: str, host: str) -> bool:
    pattern = pattern.rstrip(".").lower()
    if not pattern:
        return False
    if pattern == host:
        return True
    pattern_labels = pattern.split(".")
    host_labels = host.split(".")
    if pattern_labels[0] != "*" or "*" in ".".join(pattern_labels[1:]):
        return False
    # "*.com" names a whole top-level domain: never accepted.
    if len(pattern_labels) < 3 or len(pattern_labels) != len(host_labels):
        return False
    return bool(host_labels[0]) and pattern_labels[1:] == host_labels[1:]


def certificate_names_host(cert: dict[str, Any] | None, host: str) -> bool:
    """True if ``cert`` (as ``SSLSocket.getpeercert()`` returns it) names ``host``."""
    if not cert or not host:
        return False
    host = host.rstrip(".").lower()
    if _is_ip_address(host):
        ip_names = [
            value for kind, value in cert.get("subjectAltName", ())
            if kind == "IP Address"
        ]
        try:
            wanted = ipaddress.ip_address(host)
            return any(ipaddress.ip_address(name.strip()) == wanted for name in ip_names)
        except ValueError:
            return False

    dns_names = [
        value for kind, value in cert.get("subjectAltName", ())
        if kind == "DNS"
    ]
    if not dns_names:
        dns_names = [
            value
            for rdn in cert.get("subject", ())
            for key, value in rdn
            if key == "commonName"
        ]
    return any(_dns_name_matches(name, host) for name in dns_names)


class NameCheckedSSLSocket(ssl.SSLSocket):
    """An SSLSocket that refuses a peer whose certificate does not name the host.

    Set as a context's ``sslsocket_class`` with ``check_hostname`` off and
    ``verify_mode`` CERT_REQUIRED: OpenSSL still verifies the chain, and the
    name is checked here once the handshake is complete.
    """

    def do_handshake(self, block: bool = False) -> None:
        super().do_handshake(block)
        host = self.server_hostname
        if not host:
            self.close()
            raise ssl.SSLCertVerificationError(
                "No host name to check the broker's certificate against."
            )
        if not certificate_names_host(self.getpeercert(), host):
            self.close()
            raise ssl.SSLCertVerificationError(
                f"Hostname mismatch, certificate is not valid for '{host}'."
            )


def check_host_names_after_handshake(context: ssl.SSLContext) -> None:
    """Make ``context`` check the peer's name itself, on any OpenSSL.

    The chain is still verified by OpenSSL (``verify_mode`` is set to
    CERT_REQUIRED). Clients that read ``check_hostname`` to decide whether to
    check the name again (paho) see it off and leave it to the socket.
    """
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED
    context.sslsocket_class = NameCheckedSSLSocket
