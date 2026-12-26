import os
import re
import ssl
import sys

import pytest

import conftest
from lib import https, scout

FUTURE = "\nThe certificate validity starts in the future\n"
UNTRUSTED = "\nThe certificate is not correctly signed by the trusted CA\n"
CERTS = os.path.join(conftest.ROOT, "certs")


class FakeContext:
    """The real SSLContext; error is what a handshake raises."""
    error = None

    def __init__(self, protocol):
        self.verify_mode = None
        self.loaded = []

    def load_verify_locations(self, data):
        if data == b"junk":
            raise ValueError("invalid cert")
        self.loaded.append(data)

    def wrap_socket(self, sock, server_hostname=None):
        if self.error:
            raise self.error
        return (self, sock, server_hostname)


@pytest.fixture
def certs(monkeypatch, tmp_path):
    monkeypatch.setattr(https, "_checked", None)
    monkeypatch.setattr(https._tls, "SSLContext", FakeContext)
    monkeypatch.setattr(FakeContext, "error", None)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "certs").mkdir()
    return tmp_path / "certs"


def wrap():
    """The same steps as MicroPython's requests library."""
    import tls
    context = tls.SSLContext(tls.PROTOCOL_TLS_CLIENT)
    context.verify_mode = tls.CERT_NONE
    return context.wrap_socket("socket", server_hostname="bb.test")


def test_requests_cannot_turn_the_check_off(certs):
    (certs / "a.der").write_bytes(b"A")
    context, sock, name = wrap()
    assert context.verify_mode == https._tls.CERT_REQUIRED
    assert (context.loaded, sock, name) == ([b"A"], "socket", "bb.test")


def test_one_unreadable_certificate_does_not_block_the_others(certs):
    (certs / "a.der").write_bytes(b"junk")
    (certs / "b.der").write_bytes(b"B")
    assert wrap()[0].loaded == [b"B"]


@pytest.mark.parametrize("content", [None, b"junk"])
def test_no_usable_certificates_means_no_connection(certs, content):
    if content:
        (certs / "a.der").write_bytes(content)
    with pytest.raises(https.CertificateError) as error:
        wrap()
    assert scout.error_reason(error.value) == "No CA certs"


@pytest.mark.parametrize("message, reason", [
    (UNTRUSTED, "Bad certificate"), (FUTURE, "Clock not set")])
def test_refused_certificate(certs, monkeypatch, message, reason):
    (certs / "a.der").write_bytes(b"A")
    monkeypatch.setattr(FakeContext, "error", ValueError(message))
    with pytest.raises(https.CertificateError) as error:
        wrap()
    assert scout.error_reason(error.value) == reason
    assert len(reason) <= 16
    assert not scout._may_have_arrived(error.value)


def test_included_certificates_are_valid_cas():
    names = os.listdir(CERTS)
    assert names
    for name in names:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with open(os.path.join(CERTS, name), "rb") as f:
            context.load_verify_locations(cadata=f.read())
        assert context.cert_store_stats()["x509_ca"] == 1, name


@pytest.mark.parametrize("script", ["deploy.sh", "verify.sh"])
def test_scripts_include_every_certificate(script):
    with open(os.path.join(conftest.ROOT, "scripts", script)) as f:
        listed = re.findall(r"^    certs/(\S+)$", f.read(), re.M)
    assert sorted(listed) == sorted(os.listdir(CERTS))


# --- the whole app ------------------------------------------------------------

def refuse(sim, reason, when):
    def fault(method, path):
        if when():
            return sys.modules["lib.https"].CertificateError("refused", reason)
    sim.server.fault = fault


def test_boot_keeps_asking_for_the_time_until_it_is_known(sim):
    sim.ntp = False
    refuse(sim, "Clock not set", lambda: not sim.synced)
    sim.at(40, lambda: setattr(sim, "ntp", True))
    sim.run(60)
    assert sim.shown("Clock not set", before=40)
    assert set(sim.ntp_hosts[:2]) == {"pool.ntp.org", "time.cloudflare.com"}
    assert "BabyScout ready" in sim.lines


def test_bad_certificate_is_named_on_screen(sim):
    refuse(sim, "Bad certificate", lambda: True)
    sim.run(30)
    assert sim.shown("Bad certificate")
    assert not sim.shown("BabyScout ready")


def test_press_with_a_bad_certificate_is_recorded_when_pressed_again(sim):
    refuse(sim, "Bad certificate", lambda: 19000 < sim.ms < 30000)
    sim.press("Wet Diaper", 20)
    sim.press("Wet Diaper", 40)
    sim.run(50)
    assert sim.shown("Bad certificate", after=20, before=39)
    assert len(sim.server.entries) == 1
