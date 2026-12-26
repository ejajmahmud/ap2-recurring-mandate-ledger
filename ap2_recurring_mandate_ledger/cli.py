"""CLI entrypoint for ap2-recurring-mandate-ledger."""
import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .core import Ap2MandateLedger, MandateLedgerError, RecurringMandate, sign_mandate


def _run_demo() -> dict:
    secret = b"ap2-demo-signing-key"
    mandate = sign_mandate(
        RecurringMandate(
            mandate_id="mnd-sub-01",
            user_id="usr-alice",
            merchant_id="merch-compute",
            currency="USD",
            max_charge_cents=3000,
            window_cap_cents=5000,
            window_days=30,
            min_interval_seconds=86400,
            expires_at=5000000,
        ),
        secret,
    )
    ledger = Ap2MandateLedger(secret)
    ledger.register_mandate(mandate)
    d1 = ledger.authorize_charge("mnd-sub-01", "chg-1", "merch-compute", 2500, "USD", now=1000000)
    d2 = ledger.authorize_charge("mnd-sub-01", "chg-2", "merch-compute", 2500, "USD", now=1000500)
    d3 = ledger.authorize_charge("mnd-sub-01", "chg-3", "merch-compute", 2500, "USD", now=1100000)
    d4 = ledger.authorize_charge("mnd-sub-01", "chg-4", "merch-compute", 1000, "USD", now=1200000)
    return {
        "demo": True,
        "mandate": mandate.to_dict(),
        "decisions": [d1.to_dict(), d2.to_dict(), d3.to_dict(), d4.to_dict()],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ap2-recurring-mandate-ledger",
        description="Verify AP2 recurring subscription mandates and enforce rolling spend caps.",
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in AP2 recurring mandate simulation")
    parser.add_argument("--input", type=str, help="Path to JSON file with {secret, mandate, charges}")
    args = parser.parse_args(argv)

    if args.demo:
        print(json.dumps(_run_demo(), indent=2))
        return 0

    if not args.input:
        parser.error("Provide --input <ledger.json> or --demo")

    try:
        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        secret = str(raw["secret"]).encode("utf-8")
        m_data = raw["mandate"]
        mandate = RecurringMandate(**m_data)
        if not mandate.signature:
            mandate = sign_mandate(mandate, secret)
        ledger = Ap2MandateLedger(secret)
        ledger.register_mandate(mandate)
        decisions = [
            ledger.authorize_charge(
                mandate_id=mandate.mandate_id,
                charge_id=c["charge_id"],
                merchant_id=c["merchant_id"],
                amount_cents=int(c["amount_cents"]),
                currency=c["currency"],
                now=int(c["now"]),
            ).to_dict()
            for c in raw.get("charges", [])
        ]
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError, MandateLedgerError) as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps({"decisions": decisions}, indent=2))
    return 0 if all(d["approved"] for d in decisions) else 1


if __name__ == "__main__":
    raise SystemExit(main())
