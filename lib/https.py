"""
Checks the server's certificate on every HTTPS request.

MicroPython's requests library encrypts but accepts any certificate, so anyone
able to intercept the traffic could read the BabyBuddy and Cloudflare tokens.
It has no option for this, but it imports `tls` anew for each request, so
importing this module puts a checking stand-in there.

Trusted: every certificate (DER or PEM) in the certs/ directory. Those included
are the root CAs that Cloudflare and Let's Encrypt use. They are roots, not
the current issuer, because Cloudflare may change issuer at any renewal.

With no usable certificate, HTTPS fails; it is never used unchecked.
"""
import sys
import uos as os
import tls

from lib.utils import log

CERTS_DIR = "certs"
CLOCK_NOT_SET = "Clock not set"

_tls = getattr(tls, "real", tls)  # the stand-in, if this is imported twice
_checked = None  # the shared SSLContext, made on first use


class CertificateError(OSError):
    """The server could not be verified, so nothing was sent to it."""
    # An OSError because requests closes its socket only for those.
    def __init__(self, message, reason="Bad certificate"):
        super().__init__(message)
        self.reason = reason


def _context():
    global _checked
    if _checked is None:
        context = _tls.SSLContext(_tls.PROTOCOL_TLS_CLIENT)
        context.verify_mode = _tls.CERT_REQUIRED
        loaded = 0
        try:
            names = os.listdir(CERTS_DIR)
        except OSError:
            names = []
        for name in names:
            try:
                with open(CERTS_DIR + "/" + name, "rb") as f:
                    context.load_verify_locations(f.read())
                loaded += 1
            except (OSError, ValueError) as e:
                log("Ignoring " + CERTS_DIR + "/" + name + ": " + str(e))
        if not loaded:
            raise CertificateError("No CA certificates in " + CERTS_DIR + "/", "No CA certs")
        _checked = context
    return _checked


class _Context:
    """What requests gets as its SSLContext."""
    verify_mode = None  # requests sets CERT_NONE here; it has no effect

    def wrap_socket(self, sock, server_hostname=None):
        try:
            return _context().wrap_socket(sock, server_hostname=server_hostname)
        except ValueError as e:
            # mbedTLS explains a failed check in words, one cause per line.
            message = "Certificate not accepted for " + str(server_hostname) + ": " + str(e).strip()
            if "starts in the future" in message:
                raise CertificateError(message, CLOCK_NOT_SET)
            raise CertificateError(message)


class _CheckedTls:
    real = _tls
    PROTOCOL_TLS_CLIENT = _tls.PROTOCOL_TLS_CLIENT
    CERT_NONE = _tls.CERT_NONE

    @staticmethod
    def SSLContext(protocol):
        return _Context()


sys.modules["tls"] = _CheckedTls
