"""The broker's name is checked the same way on every OpenSSL.

Anycubic's international broker certificate names its host only in the common
name (``*.anycubic.com``, no subjectAltName). OpenSSL 4 no longer falls back to
the common name, so leaving the check to OpenSSL refuses the real broker there.
These tests build the same shape of chain (a private root, a leaf with the name
only in the CN), serve it locally, and connect the way the library does,
through paho, on whatever OpenSSL the tests run against.
"""

from __future__ import annotations

import datetime
import socket
import ssl
import threading
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from paho.mqtt import client as mqtt_client

from anycubic_cloud_api.helpers.tls import (
    NameCheckedSSLSocket,
    certificate_names_host,
    check_host_names_after_handshake,
)

BROKER = "mqtt-universe.anycubic.com"


# --- the name rules -----------------------------------------------------------

def _cn(name: str) -> dict:
    return {"subject": ((("commonName", name),),)}


@pytest.mark.parametrize(
    ("cert", "host", "named"),
    [
        (_cn("*.anycubic.com"), BROKER, True),                     # the real broker
        (_cn("*.anycubic.com"), "MQTT-Universe.Anycubic.com.", True),
        (_cn("mqtt-universe.anycubic.com"), BROKER, True),
        (_cn("*.anycubic.com"), "anycubic.com", False),            # one label, not none
        (_cn("*.anycubic.com"), "a.mqtt.anycubic.com", False),     # nor two
        (_cn("*.anycubic.com"), "mqtt.anycubic.com.evil.example", False),
        (_cn("*.example.com"), BROKER, False),
        (_cn("*.com"), "anycubic.com", False),                     # no TLD wildcards
        (_cn("mqtt*.anycubic.com"), BROKER, False),                # whole label only
        (_cn("*.*.com"), "a.b.com", False),
        (_cn(""), BROKER, False),
        ({"subject": ()}, BROKER, False),
        ({}, BROKER, False),
        (None, BROKER, False),
        (_cn("*.anycubic.com"), "", False),
        # With DNS names in subjectAltName the common name is not read.
        ({"subject": ((("commonName", "*.anycubic.com"),),),
          "subjectAltName": (("DNS", "other.example"),)}, BROKER, False),
        ({"subject": ((("commonName", "x"),),),
          "subjectAltName": (("DNS", "*.anycubic.com"),)}, BROKER, True),
        # An IP address host is matched only against IP entries, never a wildcard.
        ({"subjectAltName": (("IP Address", "10.0.0.5"),)}, "10.0.0.5", True),
        (_cn("10.0.0.5"), "10.0.0.5", False),
        ({"subjectAltName": (("DNS", "*.0.0.5"),)}, "10.0.0.5", False),
    ],
)
def test_certificate_names_host(cert, host, named):
    assert certificate_names_host(cert, host) is named


def test_the_context_checks_names_itself():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    check_host_names_after_handshake(ctx)
    assert ctx.check_hostname is False
    assert ctx.verify_mode is ssl.CERT_REQUIRED
    assert ctx.sslsocket_class is NameCheckedSSLSocket


# --- a local broker with an Anycubic-shaped chain -------------------------------

def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _chain(tmp: Path, leaf_cn: str) -> tuple[Path, Path, Path]:
    """A private root (no keyUsage, as Anycubic's) and a leaf named only by CN."""
    now = datetime.datetime.now(datetime.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = (
        x509.CertificateBuilder()
        .subject_name(_name("AC Root CA test"))
        .issuer_name(_name("AC Root CA test"))
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf = (
        x509.CertificateBuilder()
        .subject_name(_name(leaf_cn))
        .issuer_name(ca.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .sign(ca_key, hashes.SHA256())
    )
    ca_path, crt_path, key_path = tmp / "ca.pem", tmp / "leaf.pem", tmp / "leaf.key"
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    crt_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(leaf_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))
    return ca_path, crt_path, key_path


class _Broker:
    """Accepts TLS connections and holds them open; speaks no MQTT."""

    def __init__(self, crt: Path, key: Path) -> None:
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(crt, key)
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.conns: list[socket.socket] = []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                raw, _ = self.sock.accept()
            except OSError:
                return
            try:
                self.conns.append(self.ctx.wrap_socket(raw, server_side=True))
            except (ssl.SSLError, OSError):
                raw.close()

    def close(self) -> None:
        self.sock.close()
        for c in self.conns:
            c.close()


@pytest.fixture
def broker_for(tmp_path, monkeypatch):
    """Serve a chain whose leaf CN is given, reachable as BROKER."""
    made: list[_Broker] = []
    real_getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        if host in (BROKER, "mqtt.example.org"):
            host = "127.0.0.1"
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)

    def make(leaf_cn: str) -> tuple[_Broker, Path]:
        ca, crt, key = _chain(tmp_path, leaf_cn)
        b = _Broker(crt, key)
        made.append(b)
        return b, ca

    yield make
    for b in made:
        b.close()


def _client_context(ca: Path) -> ssl.SSLContext:
    """The library's context, less its client certificate."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    check_host_names_after_handshake(ctx)
    ctx.load_verify_locations(ca)
    return ctx


def _paho_connect(ctx: ssl.SSLContext, host: str, port: int) -> None:
    client = mqtt_client.Client(mqtt_client.CallbackAPIVersion.VERSION2)
    client.tls_set_context(ctx)
    try:
        client.connect(host, port, keepalive=5)
    finally:
        client.socket() and client.socket().close()


def test_paho_reaches_a_broker_named_only_by_cn(broker_for):
    """The real broker's shape: refused by OpenSSL 4's own check, accepted here."""
    broker, ca = broker_for("*.anycubic.com")
    _paho_connect(_client_context(ca), BROKER, broker.port)


def test_paho_refuses_a_broker_that_names_another_host(broker_for):
    broker, ca = broker_for("*.anycubic.com")
    with pytest.raises(ssl.SSLCertVerificationError, match="Hostname mismatch"):
        _paho_connect(_client_context(ca), "mqtt.example.org", broker.port)


def test_paho_refuses_a_certificate_from_another_root(broker_for, tmp_path):
    broker, _ = broker_for("*.anycubic.com")
    other = tmp_path / "other"
    other.mkdir()
    other_ca, _, _ = _chain(other, "unused")
    with pytest.raises(ssl.SSLCertVerificationError):
        _paho_connect(_client_context(other_ca), BROKER, broker.port)
