"""Core AP2 recurring mandate ledger with HMAC-SHA256 verification and rolling spend caps."""
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


class MandateLedgerError(ValueError):
    """Raised on malformed AP2 mandate definitions or invalid signing keys."""


@dataclass(frozen=True)
class RecurringMandate:
    """Signed AP2 recurring payment mandate."""

    mandate_id: str
    user_id: str
    merchant_id: str
    currency: str
    max_charge_cents: int
    window_cap_cents: int
    window_days: int
    min_interval_seconds: int
    expires_at: int
    signature: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mandate_id": self.mandate_id,
            "user_id": self.user_id,
            "merchant_id": self.merchant_id,
            "currency": self.currency,
            "max_charge_cents": self.max_charge_cents,
            "window_cap_cents": self.window_cap_cents,
            "window_days": self.window_days,
            "min_interval_seconds": self.min_interval_seconds,
            "expires_at": self.expires_at,
            "signature": self.signature,
        }


@dataclass(frozen=True)
class ChargeRecord:
    """Recorded approved AP2 charge inside the rolling ledger."""

    charge_id: str
    mandate_id: str
    merchant_id: str
    amount_cents: int
    currency: str
    charged_at: int


@dataclass(frozen=True)
class ChargeDecision:
    """Result of evaluating a charge against an AP2 recurring mandate."""

    approved: bool
    mandate_id: str
    charge_id: str
    code: str
    reason: str
    remaining_window_cents: int
    next_eligible_at: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "approved": self.approved,
            "mandate_id": self.mandate_id,
            "charge_id": self.charge_id,
            "code": self.code,
            "reason": self.reason,
            "remaining_window_cents": self.remaining_window_cents,
            "next_eligible_at": self.next_eligible_at,
        }


def canonical_mandate_payload(mandate: RecurringMandate) -> bytes:
    """Produce deterministic canonical JSON bytes for HMAC-SHA256 signing."""
    body = {
        "mandate_id": mandate.mandate_id,
        "user_id": mandate.user_id,
        "merchant_id": mandate.merchant_id,
        "currency": mandate.currency.upper(),
        "max_charge_cents": mandate.max_charge_cents,
        "window_cap_cents": mandate.window_cap_cents,
        "window_days": mandate.window_days,
        "min_interval_seconds": mandate.min_interval_seconds,
        "expires_at": mandate.expires_at,
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_mandate(mandate: RecurringMandate, secret: bytes) -> RecurringMandate:
    """Compute HMAC-SHA256 signature and return a signed RecurringMandate."""
    if not secret:
        raise MandateLedgerError("Signing secret must not be empty.")
    sig = hmac.new(secret, canonical_mandate_payload(mandate), hashlib.sha256).hexdigest()
    return RecurringMandate(
        mandate_id=mandate.mandate_id,
        user_id=mandate.user_id,
        merchant_id=mandate.merchant_id,
        currency=mandate.currency.upper(),
        max_charge_cents=mandate.max_charge_cents,
        window_cap_cents=mandate.window_cap_cents,
        window_days=mandate.window_days,
        min_interval_seconds=mandate.min_interval_seconds,
        expires_at=mandate.expires_at,
        signature=sig,
    )


def _validate_mandate_fields(m: RecurringMandate) -> None:
    if not m.mandate_id.strip() or not m.user_id.strip() or not m.merchant_id.strip():
        raise MandateLedgerError("mandate_id, user_id, and merchant_id must be non-empty.")
    if len(m.currency.strip()) != 3:
        raise MandateLedgerError(f"Expected 3-letter ISO currency code, got '{m.currency}'.")
    if m.max_charge_cents <= 0 or m.window_cap_cents < m.max_charge_cents:
        raise MandateLedgerError("window_cap_cents must be >= max_charge_cents > 0.")
    if m.window_days <= 0 or m.min_interval_seconds < 0:
        raise MandateLedgerError("window_days must be > 0 and min_interval_seconds >= 0.")


class Ap2MandateLedger:
    """In-memory AP2 recurring mandate registry, revocation list, and rolling charge ledger."""

    def __init__(self, signing_secret: bytes) -> None:
        if not isinstance(signing_secret, (bytes, bytearray)) or not signing_secret:
            raise MandateLedgerError("signing_secret must be non-empty bytes.")
        self._secret = bytes(signing_secret)
        self._mandates: Dict[str, RecurringMandate] = {}
        self._revoked: Dict[str, str] = {}
        self._charges: Dict[str, List[ChargeRecord]] = {}
        self._seen_charge_ids: Dict[str, ChargeDecision] = {}

    def verify_signature(self, mandate: RecurringMandate) -> bool:
        expected = hmac.new(self._secret, canonical_mandate_payload(mandate), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, mandate.signature)

    def register_mandate(self, mandate: RecurringMandate) -> None:
        _validate_mandate_fields(mandate)
        if not self.verify_signature(mandate):
            raise MandateLedgerError(f"Invalid HMAC-SHA256 signature for mandate '{mandate.mandate_id}'.")
        self._mandates[mandate.mandate_id] = mandate
        self._charges.setdefault(mandate.mandate_id, [])

    def revoke_mandate(self, mandate_id: str, reason: str = "user_revoked") -> None:
        if mandate_id not in self._mandates:
            raise MandateLedgerError(f"Unknown mandate_id '{mandate_id}'.")
        self._revoked[mandate_id] = reason

    def window_spend_cents(self, mandate_id: str, now: int) -> int:
        mandate = self._mandates[mandate_id]
        cutoff = now - (mandate.window_days * 86400)
        return sum(c.amount_cents for c in self._charges.get(mandate_id, []) if c.charged_at > cutoff and c.charged_at <= now)

    def authorize_charge(
        self,
        mandate_id: str,
        charge_id: str,
        merchant_id: str,
        amount_cents: int,
        currency: str,
        now: int,
    ) -> ChargeDecision:
        """Evaluate and record a recurring charge if all AP2 mandate constraints pass."""
        if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
            raise MandateLedgerError("amount_cents must be a positive integer.")
        if not isinstance(charge_id, str) or not charge_id.strip():
            raise MandateLedgerError("charge_id must be a non-empty string.")

        if charge_id in self._seen_charge_ids:
            return self._seen_charge_ids[charge_id]

        mandate = self._mandates.get(mandate_id)
        if mandate is None:
            return ChargeDecision(False, mandate_id, charge_id, "UNKNOWN_MANDATE", "Mandate is not registered.", 0, 0)

        if mandate_id in self._revoked:
            return ChargeDecision(
                False, mandate_id, charge_id, "MANDATE_REVOKED",
                f"Mandate revoked: {self._revoked[mandate_id]}.", 0, 0,
            )

        if now > mandate.expires_at:
            return ChargeDecision(False, mandate_id, charge_id, "MANDATE_EXPIRED", "Mandate has expired.", 0, 0)

        if merchant_id != mandate.merchant_id:
            return ChargeDecision(
                False, mandate_id, charge_id, "MERCHANT_MISMATCH",
                f"Merchant '{merchant_id}' does not match pinned '{mandate.merchant_id}'.", 0, 0,
            )

        if currency.upper() != mandate.currency:
            return ChargeDecision(
                False, mandate_id, charge_id, "CURRENCY_MISMATCH",
                f"Currency '{currency}' does not match '{mandate.currency}'.", 0, 0,
            )

        spent = self.window_spend_cents(mandate_id, now)
        remaining = max(0, mandate.window_cap_cents - spent)

        history = self._charges.get(mandate_id, [])
        last_charge_at = history[-1].charged_at if history else 0
        next_eligible = last_charge_at + mandate.min_interval_seconds if history else now

        if amount_cents > mandate.max_charge_cents:
            return ChargeDecision(
                False, mandate_id, charge_id, "PER_CHARGE_CAP_EXCEEDED",
                f"Charge {amount_cents}c exceeds max_charge_cents={mandate.max_charge_cents}c.",
                remaining, next_eligible,
            )

        if history and now < next_eligible:
            return ChargeDecision(
                False, mandate_id, charge_id, "CADENCE_TOO_FREQUENT",
                f"Next eligible charge at {next_eligible}, current time {now}.",
                remaining, next_eligible,
            )

        if spent + amount_cents > mandate.window_cap_cents:
            return ChargeDecision(
                False, mandate_id, charge_id, "ROLLING_WINDOW_CAP_EXCEEDED",
                f"Charge {amount_cents}c + window spend {spent}c exceeds cap {mandate.window_cap_cents}c.",
                remaining, next_eligible,
            )

        record = ChargeRecord(
            charge_id=charge_id,
            mandate_id=mandate_id,
            merchant_id=merchant_id,
            amount_cents=amount_cents,
            currency=mandate.currency,
            charged_at=now,
        )
        self._charges[mandate_id].append(record)
        decision = ChargeDecision(
            approved=True,
            mandate_id=mandate_id,
            charge_id=charge_id,
            code="CHARGE_APPROVED",
            reason="AP2 recurring charge authorized and recorded.",
            remaining_window_cents=remaining - amount_cents,
            next_eligible_at=now + mandate.min_interval_seconds,
        )
        self._seen_charge_ids[charge_id] = decision
        return decision
