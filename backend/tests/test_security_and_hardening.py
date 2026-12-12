"""Pure unit tests covering security, numeric bounds, rate limiting, and production config."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError
from starlette.requests import Request

from joddi.core.config import Settings
from joddi.core.enums import CurrencyCode
from joddi.core.money import VIENTIANE_TZ, parse_monetary_amount
from joddi.core.rate_limit import extract_client_ip
from joddi.core.redis import InProcessRateLimiter
from joddi.modules.fx.schemas import UpdateExchangeRateRequest
from joddi.modules.holds_fees.schemas import InterestRunRequest


def test_parse_monetary_amount_rejects_huge_numbers_and_precision_overflow() -> None:
    assert parse_monetary_amount("125.50", CurrencyCode.USD) == Decimal("125.50")

    for bad in ("9" * 30, "1000000000000000", "9" * 16 + ".00"):
        with pytest.raises(ValueError, match="maximum supported precision|precision"):
            parse_monetary_amount(bad, CurrencyCode.USD)


def test_update_exchange_rate_request_rejects_overflow_and_non_finite() -> None:
    req = UpdateExchangeRateRequest(
        base_currency=CurrencyCode.USD,
        quote_currency=CurrencyCode.THB,
        rate="34.50",
        spread_bps=25,
    )
    assert req.rate == "34.50000000"

    for bad in ("1e25", "100000000000", "NaN", "Infinity", "0", "-1"):
        with pytest.raises(ValidationError):
            UpdateExchangeRateRequest(
                base_currency=CurrencyCode.USD,
                quote_currency=CurrencyCode.THB,
                rate=bad,
            )


def test_interest_run_request_rejects_future_or_overlong_periods() -> None:
    from datetime import datetime

    today = datetime.now(VIENTIANE_TZ).date()
    valid = InterestRunRequest(
        period_start=today - timedelta(days=30),
        period_end=today,
    )
    assert valid.period_end == today

    with pytest.raises(ValidationError):
        InterestRunRequest(
            period_start=today,
            period_end=today + timedelta(days=1),
        )

    with pytest.raises(ValidationError):
        InterestRunRequest(
            period_start=today - timedelta(days=400),
            period_end=today,
        )


def test_production_settings_require_secure_secrets_and_mfa_key() -> None:
    fernet_key = Fernet.generate_key().decode("utf-8")
    valid = Settings(
        app_env="production",
        app_debug=False,
        cookie_secure=True,
        jwt_secret_key="x" * 48,
        mfa_encryption_key=fernet_key,
        ai_provider="deepseek",
        ai_api_key="sk-live-deepseek-demo",
    )
    assert valid.ai_provider == "deepseek"

    # Missing MFA_ENCRYPTION_KEY in production
    with pytest.raises(ValidationError, match="MFA_ENCRYPTION_KEY"):
        Settings(
            app_env="production",
            app_debug=False,
            cookie_secure=True,
            jwt_secret_key="x" * 48,
            mfa_encryption_key="",
            ai_provider="mock",
        )

    # Invalid Fernet key
    with pytest.raises(ValidationError, match="MFA_ENCRYPTION_KEY"):
        Settings(
            app_env="development",
            mfa_encryption_key="not-a-fernet-key",
        )

    # APP_DEBUG=True forbidden in production
    with pytest.raises(ValidationError, match="APP_DEBUG"):
        Settings(
            app_env="production",
            app_debug=True,
            cookie_secure=True,
            jwt_secret_key="x" * 48,
            mfa_encryption_key=fernet_key,
            ai_provider="mock",
        )

    # Missing AI_API_KEY when AI_PROVIDER=deepseek in production
    with pytest.raises(ValidationError, match="AI_API_KEY"):
        Settings(
            app_env="production",
            app_debug=False,
            cookie_secure=True,
            jwt_secret_key="x" * 48,
            mfa_encryption_key=fernet_key,
            ai_provider="deepseek",
            ai_api_key="",
        )


def test_extract_client_ip_handles_multiple_forwarded_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_settings = SimpleNamespace(trusted_proxy_ips=["172.16.0.0/12"])
    monkeypatch.setattr("joddi.core.rate_limit.get_settings", lambda: fake_settings)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "client": ("172.18.0.5", 54321),
        "headers": [
            (b"x-forwarded-for", b"9.9.9.9"),
            (b"x-forwarded-for", b"203.0.113.42"),
        ],
    }
    req = Request(scope)
    assert extract_client_ip(req) == "203.0.113.42"


def test_in_process_rate_limiter_preserves_long_windows_on_eviction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 1_700_000_000.0
    monkeypatch.setattr("joddi.core.redis.time.time", lambda: now)

    limiter = InProcessRateLimiter(max_buckets=3)
    assert limiter.check("long:user1", limit=2, window_seconds=86_400)[0] is True
    now += 120.0
    assert limiter.check("short:ip1", limit=2, window_seconds=60)[0] is True
    assert limiter.check("short:ip2", limit=2, window_seconds=60)[0] is True

    # Advance past short windows (60s) while long window (86400s) is still active
    now += 65.0
    assert limiter.check("short:ip3", limit=2, window_seconds=60)[0] is True
    # Long bucket must still remember the earlier hit and allow only 1 more hit (limit=2)
    allowed_second, rem, _ = limiter.check("long:user1", limit=2, window_seconds=86_400)
    assert allowed_second is True
    assert rem == 0
    allowed_third, _, _ = limiter.check("long:user1", limit=2, window_seconds=86_400)
    assert allowed_third is False
    assert date.today() >= date(2020, 1, 1)
