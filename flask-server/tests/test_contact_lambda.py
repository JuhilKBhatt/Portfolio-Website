# ./flask-server/tests/test_contact_lambda.py
import base64
import importlib.util
import json
from pathlib import Path

import pytest

HANDLER_PATH = Path(__file__).resolve().parents[2] / "aws-lambda" / "contact_handler.py"
_SPEC = importlib.util.spec_from_file_location("contact_handler", HANDLER_PATH)
contact_handler = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(contact_handler)


class FakeSESClient:
    def __init__(self, should_fail=False):
        self.calls = []
        self.should_fail = should_fail

    def send_email(self, **kwargs):
        self.calls.append(kwargs)
        if self.should_fail:
            raise RuntimeError("Internal SES secret details")
        return {"MessageId": "msg-123"}


def _event(method="POST", body=None, headers=None, ip="203.0.113.10", is_base64=False):
    default_headers = {"origin": "https://juhilkbhatt.com", "content-type": "application/json"}
    if headers is not None:
        default_headers = headers
    event = {
        "requestContext": {
            "http": {
                "method": method,
                "sourceIp": ip,
            }
        },
        "headers": default_headers,
        "isBase64Encoded": is_base64,
    }
    if body is not None:
        event["body"] = body if isinstance(body, str) else json.dumps(body)
    return event


@pytest.fixture(autouse=True)
def env_and_limiter(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGIN", "https://juhilkbhatt.com")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-turnstile-secret")
    monkeypatch.setenv("SES_SENDER_EMAIL", "noreply@juhilkbhatt.com")
    monkeypatch.setenv("SES_RECIPIENT_EMAIL", "owner@juhilkbhatt.com")
    monkeypatch.setenv("RATE_LIMIT_MAX", "5")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    contact_handler.reset_rate_limiter()
    yield
    contact_handler.reset_rate_limiter()


def test_options_preflight_allows_configured_origin():
    # Given an OPTIONS preflight from the allowed origin, Then 204 with CORS headers
    resp = contact_handler.lambda_handler(_event(method="OPTIONS"), None)
    assert resp["statusCode"] == 204
    headers = resp["headers"]
    assert headers["Access-Control-Allow-Origin"] == "https://juhilkbhatt.com"
    assert headers["Access-Control-Allow-Methods"] == "POST, OPTIONS"
    assert headers["Allow"] == "POST, OPTIONS"


def test_options_preflight_omits_acao_for_other_origin():
    # Given an OPTIONS preflight from an untrusted origin, Then no ACAO header is returned
    resp = contact_handler.lambda_handler(
        _event(method="OPTIONS", headers={"origin": "https://evil.example"}),
        None,
    )
    assert resp["statusCode"] == 204
    assert "Access-Control-Allow-Origin" not in resp["headers"]


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE", "PATCH"])
def test_non_post_methods_return_405_before_turnstile(method, monkeypatch):
    # Given a disallowed HTTP method, Then 405 without invoking Turnstile
    def fail_turnstile(_token, _ip):
        raise AssertionError("Turnstile should not be called for disallowed methods")

    monkeypatch.setattr(contact_handler, "verify_turnstile", fail_turnstile, raising=False)
    resp = contact_handler.lambda_handler(_event(method=method, body="{bad"), None)
    assert resp["statusCode"] == 405
    assert resp["headers"]["Allow"] == "POST, OPTIONS"
    assert json.loads(resp["body"]) == {"error": "Method not allowed"}


@pytest.mark.parametrize("raw_body", ["", "{not valid json", "[]", '"hello"', "123"])
def test_malformed_or_non_object_json_returns_generic_400(raw_body):
    # Given invalid or non-object JSON, Then 400 with no Python parser details leaked
    resp = contact_handler.lambda_handler(_event(body=raw_body), None)
    assert resp["statusCode"] == 400
    body = json.loads(resp["body"])
    assert body == {"error": "Invalid JSON payload"}
    assert "Expecting value" not in resp["body"]


def test_oversized_payload_returns_413():
    # Given a body larger than 16384 bytes, Then 413 Payload too large
    big_body = "a" * 16385
    resp = contact_handler.lambda_handler(_event(body=big_body), None)
    assert resp["statusCode"] == 413
    assert json.loads(resp["body"]) == {"error": "Payload too large"}


def test_base64_encoded_body_is_decoded(monkeypatch):
    # Given a base64-encoded valid payload, Then it is decoded and processed
    fake_ses = FakeSESClient()
    monkeypatch.setattr(contact_handler, "verify_turnstile", lambda token, ip: True, raising=False)
    monkeypatch.setattr(contact_handler, "get_ses_client", lambda: fake_ses, raising=False)
    payload = {
        "name": "Ada Lovelace",
        "email": "ada@example.com",
        "message": "Hello from base64!",
        "cf-turnstile-response": "valid-token",
    }
    encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    resp = contact_handler.lambda_handler(_event(body=encoded, is_base64=True), None)
    assert resp["statusCode"] == 200
    assert len(fake_ses.calls) == 1


def test_rate_limit_triggers_429_before_turnstile(monkeypatch):
    # Given more than RATE_LIMIT_MAX requests from the same IP, Then 429 before Turnstile
    turnstile_calls = []
    monkeypatch.setattr(
        contact_handler,
        "verify_turnstile",
        lambda token, ip: turnstile_calls.append((token, ip)) or False,
        raising=False,
    )
    payload = {"cf-turnstile-response": "bad-token"}
    for _ in range(5):
        resp = contact_handler.lambda_handler(_event(body=payload, ip="198.51.100.7"), None)
        assert resp["statusCode"] == 403

    limited = contact_handler.lambda_handler(_event(body=payload, ip="198.51.100.7"), None)
    assert limited["statusCode"] == 429
    assert limited["headers"]["Retry-After"] == "60"
    assert len(turnstile_calls) == 5


@pytest.mark.parametrize("token", [None, "", "   ", 123, "x" * 2049])
def test_missing_or_invalid_turnstile_token_returns_400(token):
    # Given a missing, empty, non-string, or oversized token, Then 400
    payload = {"name": "Ada", "email": "ada@example.com", "message": "Hi"}
    if token is not None:
        payload["cf-turnstile-response"] = token
    resp = contact_handler.lambda_handler(_event(body=payload), None)
    assert resp["statusCode"] == 400
    assert json.loads(resp["body"]) == {"error": "Verification token is required"}


def test_failed_turnstile_verification_returns_403(monkeypatch):
    # Given Turnstile rejects the token, Then 403 Spam verification failed
    monkeypatch.setattr(contact_handler, "verify_turnstile", lambda token, ip: False, raising=False)
    payload = {
        "name": "Ada",
        "email": "ada@example.com",
        "message": "Hi",
        "cf-turnstile-response": "bad-token",
    }
    resp = contact_handler.lambda_handler(_event(body=payload), None)
    assert resp["statusCode"] == 403
    assert json.loads(resp["body"]) == {"error": "Spam verification failed"}


@pytest.mark.parametrize(
    "bad_email",
    [
        "",
        "not-an-email",
        "ada@example.com\r\nBcc: attacker@evil.example",
        "ada\n@example.com",
        "ada smith@example.com",
        ("a" * 250) + "@b.co",
    ],
)
def test_invalid_or_header_injected_email_returns_400(bad_email, monkeypatch):
    # Given an invalid or CRLF-containing email, Then 400 and SES is never called
    fake_ses = FakeSESClient()
    monkeypatch.setattr(contact_handler, "verify_turnstile", lambda token, ip: True, raising=False)
    monkeypatch.setattr(contact_handler, "get_ses_client", lambda: fake_ses, raising=False)
    payload = {
        "name": "Ada",
        "email": bad_email,
        "message": "Hello",
        "cf-turnstile-response": "valid-token",
    }
    resp = contact_handler.lambda_handler(_event(body=payload), None)
    assert resp["statusCode"] == 400
    assert len(fake_ses.calls) == 0


def test_post_turnstile_field_validation(monkeypatch):
    # Given invalid name, message, or optional metadata lengths, Then 400
    fake_ses = FakeSESClient()
    monkeypatch.setattr(contact_handler, "verify_turnstile", lambda token, ip: True, raising=False)
    monkeypatch.setattr(contact_handler, "get_ses_client", lambda: fake_ses, raising=False)

    cases = [
        {"name": "  ", "email": "ada@example.com", "message": "Hello"},
        {"name": "a" * 101, "email": "ada@example.com", "message": "Hello"},
        {"name": "Ada", "email": "ada@example.com", "message": ""},
        {"name": "Ada", "email": "ada@example.com", "message": "m" * 5001},
        {"name": "Ada", "email": "ada@example.com", "message": "Hi", "company": "c" * 151},
        {"name": "Ada", "email": "ada@example.com", "message": "Hi", "opportunityType": "o" * 101},
        {"name": "Ada", "email": "ada@example.com", "message": "Hi", "compensation": "x" * 101},
    ]
    for idx, fields in enumerate(cases):
        fields["cf-turnstile-response"] = "valid-token"
        resp = contact_handler.lambda_handler(_event(body=fields, ip=f"198.51.100.{idx + 1}"), None)
        assert resp["statusCode"] == 400
    assert len(fake_ses.calls) == 0


def test_valid_submission_sanitizes_headers_and_sends_ses_email(monkeypatch):
    # Given a valid payload with CRLF in single-line metadata, Then SES receives sanitized Subject
    fake_ses = FakeSESClient()
    monkeypatch.setattr(contact_handler, "verify_turnstile", lambda token, ip: True, raising=False)
    monkeypatch.setattr(contact_handler, "get_ses_client", lambda: fake_ses, raising=False)
    payload = {
        "name": "Ada\r\nBcc: evil@example.com",
        "email": "ada@example.com",
        "company": "Analytical\r\nEngines",
        "opportunityType": "Full-Time\nRole",
        "compensation": "$150k\r\nBonus",
        "message": "Interested in chatting.",
        "cf-turnstile-response": "valid-token",
    }
    resp = contact_handler.lambda_handler(_event(body=payload), None)
    assert resp["statusCode"] == 200
    assert len(fake_ses.calls) == 1
    call = fake_ses.calls[0]
    assert call["Source"] == "noreply@juhilkbhatt.com"
    assert call["Destination"] == {"ToAddresses": ["owner@juhilkbhatt.com"]}
    assert call["ReplyToAddresses"] == ["ada@example.com"]
    subject = call["Message"]["Subject"]["Data"]
    assert "\r" not in subject
    assert "\n" not in subject
    assert "Ada" in subject


def test_ses_failure_returns_generic_500(monkeypatch):
    # Given SES raises an exception, Then 500 with generic message and no secret leak
    fake_ses = FakeSESClient(should_fail=True)
    monkeypatch.setattr(contact_handler, "verify_turnstile", lambda token, ip: True, raising=False)
    monkeypatch.setattr(contact_handler, "get_ses_client", lambda: fake_ses, raising=False)
    payload = {
        "name": "Ada",
        "email": "ada@example.com",
        "message": "Hello",
        "cf-turnstile-response": "valid-token",
    }
    resp = contact_handler.lambda_handler(_event(body=payload), None)
    assert resp["statusCode"] == 500
    assert json.loads(resp["body"]) == {"error": "Failed to send message"}
    assert "secret" not in resp["body"].lower()


def test_verify_turnstile_handles_unexpected_http_exception(monkeypatch):
    # Given urlopen raises a non-URLError exception (e.g. OSError TLS reset), Then verify_turnstile returns False
    def fail_urlopen(*_args, **_kwargs):
        raise OSError("TLS reset")

    monkeypatch.setattr(contact_handler.urllib.request, "urlopen", fail_urlopen)
    assert contact_handler.verify_turnstile("tok", "203.0.113.10") is False


def test_unexpected_handler_error_returns_cors_json_500(monkeypatch):
    # Given an unexpected exception inside lambda_handler, Then CORS-enabled JSON 500 is returned
    monkeypatch.setattr(contact_handler, "verify_turnstile", lambda token, ip: True, raising=False)

    def boom(_payload):
        raise RuntimeError("boom")

    monkeypatch.setattr(contact_handler, "_validate_fields", boom)
    payload = {
        "name": "Ada",
        "email": "ada@example.com",
        "message": "Hello",
        "cf-turnstile-response": "valid-token",
    }
    resp = contact_handler.lambda_handler(_event(body=payload), None)
    assert resp["statusCode"] == 500
    assert json.loads(resp["body"]) == {"error": "Failed to send message"}
    assert resp["headers"]["Access-Control-Allow-Origin"] == "https://juhilkbhatt.com"
