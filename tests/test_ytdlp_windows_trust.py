"""yt-dlp also trusts the Windows certificate store, on top of certifi.

An inspecting proxy can sign a certificate with a root trusted by Windows
but absent from certifi. Generate a fresh loopback chain for each test and
simulate the Windows store without installing any certificate.
"""

from __future__ import annotations

import http.server
import ssl
import threading

import pytest
import trustme

from yt_downloader import tls

yt_dlp = pytest.importorskip("yt_dlp")
from yt_dlp.networking import _helper
from yt_dlp.networking.exceptions import CertificateVerifyError


@pytest.fixture
def authority():
    return trustme.CA()


@pytest.fixture
def root_der(authority):
    return ssl.PEM_cert_to_DER_cert(authority.cert_pem.bytes().decode("ascii"))


@pytest.fixture
def intercepted_server(authority):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"intercepted ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    authority.issue_cert("127.0.0.1").configure_cert(context)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"https://127.0.0.1:{server.server_address[1]}/"
        finally:
            server.shutdown()
            thread.join()


def simulate_windows_store(monkeypatch, root):
    """A Windows store holding the intercepting root, and yt-dlp's own loader.

    On Windows, importing the channel-artwork worker (tests/test_channel_artwork.py
    does at collection) already wraps yt-dlp's loader for the whole session, so
    start from the original rather than whatever is installed. The wrapper is put
    back after the test.
    """

    def enum_certificates(store):
        return [(root, "x509_asn", True)] if store == "ROOT" else []

    monkeypatch.setattr(ssl, "enum_certificates", enum_certificates, raising=False)
    current = _helper.ssl_load_certs
    monkeypatch.setattr(
        _helper, "ssl_load_certs", getattr(current, "vodforge_original", current)
    )


@pytest.fixture
def windows_store_with_intercepting_root(monkeypatch, root_der):
    simulate_windows_store(monkeypatch, root_der)


def fetch(url: str) -> bytes:
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
        return ydl.urlopen(url).read()


def test_without_the_store_yt_dlp_rejects_an_intercepting_root(
    intercepted_server, windows_store_with_intercepting_root
):
    with pytest.raises(CertificateVerifyError):
        fetch(intercepted_server)


def test_rejection_still_holds_when_the_app_wrapped_yt_dlp_earlier(
    intercepted_server, monkeypatch, root_der
):
    """Exercise both loaders even if another test already extended trust."""
    monkeypatch.setattr(
        ssl,
        "enum_certificates",
        lambda s: [(root_der, "x509_asn", True)],
        raising=False,
    )
    monkeypatch.setattr(_helper, "ssl_load_certs", _helper.ssl_load_certs)
    assert tls.extend_ytdlp_trust(platform="win32") is True  # as on Windows
    assert fetch(intercepted_server) == b"intercepted ok"
    simulate_windows_store(monkeypatch, root_der)
    with pytest.raises(CertificateVerifyError):
        fetch(intercepted_server)


def test_with_the_store_yt_dlp_accepts_it_and_keeps_certifi(
    intercepted_server, windows_store_with_intercepting_root, root_der
):
    assert tls.extend_ytdlp_trust(platform="win32") is True
    assert tls.extend_ytdlp_trust(platform="win32") is True  # idempotent
    assert fetch(intercepted_server) == b"intercepted ok"
    context = _helper.make_ssl_context()
    assert context.cert_store_stats()["x509_ca"] >= 50  # certifi still loaded
    assert root_der in context.get_ca_certs(binary_form=True)


def test_other_platforms_are_unchanged(monkeypatch):
    monkeypatch.setattr(_helper, "ssl_load_certs", _helper.ssl_load_certs)
    before = _helper.ssl_load_certs
    assert tls.extend_ytdlp_trust(platform="darwin") is False
    assert _helper.ssl_load_certs is before


def test_system_store_mode_is_not_loaded_twice(
    windows_store_with_intercepting_root, monkeypatch
):
    calls = []
    monkeypatch.setattr(
        _helper, "ssl_load_windows_store_certs", lambda _c, store: calls.append(store)
    )
    monkeypatch.setattr(_helper, "ssl_load_certs", lambda _c, _u=True: None)
    tls.extend_ytdlp_trust(platform="win32")
    _helper.ssl_load_certs(ssl.create_default_context(), False)
    assert calls == []
    _helper.ssl_load_certs(ssl.create_default_context(), True)
    assert calls == ["CA", "ROOT"]
