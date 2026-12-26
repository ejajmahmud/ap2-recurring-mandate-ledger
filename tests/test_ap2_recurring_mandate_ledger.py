"""Unit tests for ap2-recurring-mandate-ledger."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from ap2_recurring_mandate_ledger import (
    Ap2MandateLedger,
    MandateLedgerError,
    RecurringMandate,
    sign_mandate,
)
from ap2_recurring_mandate_ledger.cli import main as cli_main


def _signed(secret: bytes = b"k-123") -> RecurringMandate:
    return sign_mandate(
        RecurringMandate(
            mandate_id="m-1",
            user_id="u-1",
            merchant_id="merch-a",
            currency="USD",
            max_charge_cents=2000,
            window_cap_cents=3500,
            window_days=30,
            min_interval_seconds=100,
            expires_at=10000000,
        ),
        secret,
    )


class TestAp2RecurringMandateLedger(unittest.TestCase):
    def test_rejects_tampered_signature(self) -> None:
        secret = b"k-123"
        m = _signed(secret)
        tampered = RecurringMandate(**{**m.to_dict(), "window_cap_cents": 999999})
        ledger = Ap2MandateLedger(secret)
        with self.assertRaises(MandateLedgerError):
            ledger.register_mandate(tampered)

    def test_enforces_cadence_and_rolling_window_cap(self) -> None:
        secret = b"k-123"
        ledger = Ap2MandateLedger(secret)
        ledger.register_mandate(_signed(secret))

        d1 = ledger.authorize_charge("m-1", "c-1", "merch-a", 2000, "USD", now=1000)
        self.assertTrue(d1.approved)
        self.assertEqual(d1.remaining_window_cents, 1500)

        too_soon = ledger.authorize_charge("m-1", "c-2", "merch-a", 1000, "USD", now=1050)
        self.assertFalse(too_soon.approved)
        self.assertEqual(too_soon.code, "CADENCE_TOO_FREQUENT")

        over_cap = ledger.authorize_charge("m-1", "c-3", "merch-a", 2000, "USD", now=1200)
        self.assertFalse(over_cap.approved)
        self.assertEqual(over_cap.code, "ROLLING_WINDOW_CAP_EXCEEDED")

        # After 30 days (2592000s), window resets
        after_window = ledger.authorize_charge("m-1", "c-4", "merch-a", 2000, "USD", now=1000 + 30 * 86400 + 1)
        self.assertTrue(after_window.approved)

    def test_merchant_pinning_and_currency_match(self) -> None:
        secret = b"k-123"
        ledger = Ap2MandateLedger(secret)
        ledger.register_mandate(_signed(secret))

        wrong_merch = ledger.authorize_charge("m-1", "c-1", "merch-evil", 500, "USD", now=1000)
        self.assertFalse(wrong_merch.approved)
        self.assertEqual(wrong_merch.code, "MERCHANT_MISMATCH")

        wrong_curr = ledger.authorize_charge("m-1", "c-2", "merch-a", 500, "EUR", now=1000)
        self.assertFalse(wrong_curr.approved)
        self.assertEqual(wrong_curr.code, "CURRENCY_MISMATCH")

    def test_revocation_and_expiration(self) -> None:
        secret = b"k-123"
        ledger = Ap2MandateLedger(secret)
        ledger.register_mandate(_signed(secret))
        ledger.revoke_mandate("m-1", "fraud_suspected")

        rev = ledger.authorize_charge("m-1", "c-1", "merch-a", 500, "USD", now=1000)
        self.assertFalse(rev.approved)
        self.assertEqual(rev.code, "MANDATE_REVOKED")

    def test_idempotent_charge_id_returns_cached_decision(self) -> None:
        secret = b"k-123"
        ledger = Ap2MandateLedger(secret)
        ledger.register_mandate(_signed(secret))
        d1 = ledger.authorize_charge("m-1", "idem-1", "merch-a", 1500, "USD", now=1000)
        d2 = ledger.authorize_charge("m-1", "idem-1", "merch-a", 1500, "USD", now=1005)
        self.assertEqual(d1, d2)
        self.assertEqual(ledger.window_spend_cents("m-1", now=1005), 1500)

    def test_cli_demo_and_input(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--demo"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(len(data["decisions"]), 4)
        self.assertTrue(data["decisions"][0]["approved"])
        self.assertFalse(data["decisions"][1]["approved"])

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ledger.json"
            m = _signed(b"cli-secret")
            p.write_text(json.dumps({
                "secret": "cli-secret",
                "mandate": m.to_dict(),
                "charges": [{"charge_id": "c1", "merchant_id": "merch-a", "amount_cents": 1000, "currency": "USD", "now": 5000}],
            }), encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["--input", str(p)])
            self.assertEqual(rc2, 0)
            self.assertTrue(json.loads(buf2.getvalue())["decisions"][0]["approved"])


if __name__ == "__main__":
    unittest.main()
