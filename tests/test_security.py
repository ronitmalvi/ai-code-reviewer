import hashlib
import hmac

from app.security import verify_signature


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_valid_signature():
    assert verify_signature(b"{}", sign(b"{}", "s3cret"), "s3cret")


def test_wrong_secret_rejected():
    assert not verify_signature(b"{}", sign(b"{}", "other"), "s3cret")


def test_tampered_body_rejected():
    assert not verify_signature(b'{"a":1}', sign(b"{}", "s3cret"), "s3cret")


def test_missing_header_or_secret_rejected():
    assert not verify_signature(b"{}", None, "s3cret")
    assert not verify_signature(b"{}", sign(b"{}", ""), "")
