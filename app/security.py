"""Webhook signature verification.

GitHub signs every webhook body with your webhook secret (HMAC-SHA256) and sends
the result in the X-Hub-Signature-256 header. We recompute it and compare, so
nobody else can trigger reviews by posting fake events to our endpoint.
"""

import hashlib
import hmac


def verify_signature(payload: bytes, signature_header: str | None, secret: str) -> bool:
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    # compare_digest avoids leaking information through timing differences
    return hmac.compare_digest(expected, signature_header)
