# ./aws-lambda/contact_handler.py
"""Hardened AWS Lambda contact form handler (API Gateway + Cloudflare Turnstile + AWS SES).

Required environment variables:
  - TURNSTILE_SECRET_KEY: Cloudflare Turnstile secret key.
  - SES_SENDER_EMAIL: Verified AWS SES sender address.
  - SES_RECIPIENT_EMAIL: Destination email address.

Optional environment variables:
  - ALLOWED_ORIGIN: Exact browser origin allowed by CORS (default: https://juhilkbhatt.com).
  - RATE_LIMIT_MAX: Max POST requests per IP per window (default: 5).
  - RATE_LIMIT_WINDOW_SECONDS: Sliding window duration in seconds (default: 60).
"""
import base64
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

MAX_BODY_BYTES = 16384
MAX_TOKEN_LENGTH = 2048
TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
EMAIL_RE = re.compile(r"^[^@\s\r\n]+@[^@\s\r\n]+\.[^@\s\r\n]+$")
CRLF_RE = re.compile(r"[\r\n]+")

_rate_limit_buckets = {}

# Pre-warm boto3 and the SES client during Lambda Init (outside the invocation timeout).
try:
    import boto3 as _boto3
except ImportError:
    _boto3 = None

_ses_client = None
if _boto3 is not None:
    try:
        _ses_client = _boto3.client("ses")
    except Exception:
        _ses_client = None


def reset_rate_limiter():
    """Clear in-memory rate-limit state (intended for tests)."""
    _rate_limit_buckets.clear()


def get_ses_client():
    """Return the pre-warmed boto3 SES client, creating it lazily if needed."""
    global _ses_client
    if _ses_client is None:
        if _boto3 is not None:
            _ses_client = _boto3.client("ses")
        else:
            import boto3

            _ses_client = boto3.client("ses")
    return _ses_client


def _cors_headers(request_headers):
    allowed_origin = os.environ.get("ALLOWED_ORIGIN", "https://juhilkbhatt.com").strip()
    origin = request_headers.get("origin", "")
    headers = {
        "Vary": "Origin",
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
    }
    if origin and origin == allowed_origin:
        headers["Access-Control-Allow-Origin"] = allowed_origin
    return headers


def _json_response(status_code, payload, request_headers, extra_headers=None):
    headers = {
        "Content-Type": "application/json",
        "X-Content-Type-Options": "nosniff",
        **_cors_headers(request_headers),
    }
    if extra_headers:
        headers.update(extra_headers)
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(payload),
    }


def _extract_method(event):
    http_ctx = (event.get("requestContext") or {}).get("http") or {}
    return str(http_ctx.get("method") or event.get("httpMethod") or "").upper()


def _extract_client_ip(event):
    req_ctx = event.get("requestContext") or {}
    http_ctx = req_ctx.get("http") or {}
    identity = req_ctx.get("identity") or {}
    return str(http_ctx.get("sourceIp") or identity.get("sourceIp") or "unknown")


def _is_rate_limited(client_ip):
    max_requests = int(os.environ.get("RATE_LIMIT_MAX", "5"))
    window_seconds = int(os.environ.get("RATE_LIMIT_WINDOW_SECONDS", "60"))
    now = time.monotonic()
    cutoff = now - window_seconds

    stale_ips = [
        ip for ip, timestamps in _rate_limit_buckets.items()
        if not timestamps or timestamps[-1] <= cutoff
    ]
    for ip in stale_ips:
        _rate_limit_buckets.pop(ip, None)

    recent = [ts for ts in _rate_limit_buckets.get(client_ip, []) if ts > cutoff]
    if len(recent) >= max_requests:
        _rate_limit_buckets[client_ip] = recent
        return True, window_seconds

    recent.append(now)
    _rate_limit_buckets[client_ip] = recent
    return False, window_seconds


def _decode_body(event):
    raw = event.get("body")
    if raw is None:
        return b""
    if event.get("isBase64Encoded"):
        return base64.b64decode(raw)
    return raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)


def _strip_crlf(value):
    return CRLF_RE.sub(" ", value).strip()


def verify_turnstile(token, client_ip):
    secret = os.environ.get("TURNSTILE_SECRET_KEY", "").strip()
    if not secret:
        logger.error("TURNSTILE_SECRET_KEY is not configured")
        return False

    form_data = urllib.parse.urlencode(
        {"secret": secret, "response": token, "remoteip": client_ip}
    ).encode("utf-8")
    req = urllib.request.Request(
        TURNSTILE_VERIFY_URL,
        data=form_data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        return bool(result.get("success"))
    except Exception as exc:
        logger.warning("Turnstile verification request failed: %s", type(exc).__name__)
        return False


def _validate_optional_str(payload, field, max_len):
    value = payload.get(field, "")
    if value is None:
        return "", None
    if not isinstance(value, str):
        return None, f"Invalid {field}"
    cleaned = _strip_crlf(value)
    if len(cleaned) > max_len:
        return None, f"{field} exceeds maximum length"
    return cleaned, None


def _validate_fields(payload):
    raw_name = payload.get("name")
    if not isinstance(raw_name, str):
        return None, "Name is required"
    name = _strip_crlf(raw_name)
    if not (1 <= len(name) <= 100):
        return None, "Name must be between 1 and 100 characters"

    raw_email = payload.get("email")
    if not isinstance(raw_email, str):
        return None, "Email is required"
    if any(ch in raw_email for ch in ("\r", "\n")):
        return None, "Invalid email address"
    email = raw_email.strip()
    if not (1 <= len(email) <= 254) or any(ch.isspace() for ch in email) or not EMAIL_RE.match(email):
        return None, "Invalid email address"

    raw_message = payload.get("message")
    if not isinstance(raw_message, str):
        return None, "Message is required"
    message = raw_message.strip()
    if not (1 <= len(message) <= 5000):
        return None, "Message must be between 1 and 5000 characters"

    company, err = _validate_optional_str(payload, "company", 150)
    if err:
        return None, err
    opportunity_type, err = _validate_optional_str(payload, "opportunityType", 100)
    if err:
        return None, err
    compensation, err = _validate_optional_str(payload, "compensation", 100)
    if err:
        return None, err

    return {
        "name": name,
        "email": email,
        "message": message,
        "company": company,
        "opportunityType": opportunity_type,
        "compensation": compensation,
    }, None


def lambda_handler(event, _context):
    request_headers = {
        str(k).lower(): str(v) for k, v in ((event or {}).get("headers") or {}).items()
    }
    try:
        return _handle_request(event or {}, request_headers)
    except Exception:
        logger.exception("Unhandled error in contact handler")
        return _json_response(500, {"error": "Failed to send message"}, request_headers)


def _handle_request(event, request_headers):
    method = _extract_method(event)

    if method == "OPTIONS":
        return {
            "statusCode": 204,
            "headers": {
                "Allow": "POST, OPTIONS",
                **_cors_headers(request_headers),
            },
            "body": "",
        }

    if method != "POST":
        return _json_response(
            405,
            {"error": "Method not allowed"},
            request_headers,
            extra_headers={"Allow": "POST, OPTIONS"},
        )

    client_ip = _extract_client_ip(event)
    limited, window_seconds = _is_rate_limited(client_ip)
    if limited:
        return _json_response(
            429,
            {"error": "Too many requests. Please try again later."},
            request_headers,
            extra_headers={"Retry-After": str(window_seconds)},
        )

    try:
        raw_bytes = _decode_body(event)
    except Exception:
        return _json_response(400, {"error": "Invalid JSON payload"}, request_headers)

    if len(raw_bytes) > MAX_BODY_BYTES:
        return _json_response(413, {"error": "Payload too large"}, request_headers)

    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return _json_response(400, {"error": "Invalid JSON payload"}, request_headers)

    if not isinstance(payload, dict):
        return _json_response(400, {"error": "Invalid JSON payload"}, request_headers)

    token = payload.get("cf-turnstile-response")
    if not isinstance(token, str) or not token.strip() or len(token) > MAX_TOKEN_LENGTH:
        return _json_response(400, {"error": "Verification token is required"}, request_headers)

    if not verify_turnstile(token.strip(), client_ip):
        return _json_response(403, {"error": "Spam verification failed"}, request_headers)

    fields, validation_error = _validate_fields(payload)
    if validation_error:
        return _json_response(400, {"error": validation_error}, request_headers)

    sender = os.environ.get("SES_SENDER_EMAIL", "").strip()
    recipient = os.environ.get("SES_RECIPIENT_EMAIL", "").strip()
    if not sender or not recipient:
        logger.error("SES_SENDER_EMAIL or SES_RECIPIENT_EMAIL is not configured")
        return _json_response(500, {"error": "Failed to send message"}, request_headers)

    subject_parts = [f"Portfolio Contact: {fields['name']}"]
    if fields["company"]:
        subject_parts.append(f"({fields['company']})")
    subject = _strip_crlf(" ".join(subject_parts))[:180]

    body_lines = [
        f"Name: {fields['name']}",
        f"Email: {fields['email']}",
    ]
    if fields["company"]:
        body_lines.append(f"Company: {fields['company']}")
    if fields["opportunityType"]:
        body_lines.append(f"Opportunity Type: {fields['opportunityType']}")
    if fields["compensation"]:
        body_lines.append(f"Compensation: {fields['compensation']}")
    body_lines.extend(["", fields["message"]])

    try:
        get_ses_client().send_email(
            Source=sender,
            Destination={"ToAddresses": [recipient]},
            ReplyToAddresses=[fields["email"]],
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {"Text": {"Data": "\n".join(body_lines), "Charset": "UTF-8"}},
            },
        )
    except Exception:
        logger.exception("Failed to send contact email via SES")
        return _json_response(500, {"error": "Failed to send message"}, request_headers)

    return _json_response(200, {"status": "sent"}, request_headers)
