import hashlib
import hmac
from fastapi import HTTPException, Request
from app.config import settings

async def verify_github_signature(request: Request) -> bytes:
    signature_header = request.headers.get("X-Hub-Signature-256")
    if not signature_header:
        raise HTTPException(status_code=401, detail="Missing X-Hub-Signature-256 header")

    raw_body = await request.body()
    expected_mac = hmac.new(
        settings.github_webhook_secret.encode("utf-8"),
        msg=raw_body,
        digestmod=hashlib.sha256,
    )
    expected_signature = f"sha256={expected_mac.hexdigest()}"

    if not hmac.compare_digest(expected_signature, signature_header):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    return raw_body