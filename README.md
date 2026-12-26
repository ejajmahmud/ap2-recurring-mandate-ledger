# AP2 Recurring Mandate Ledger ⚡

<p align="center">
  <img src="assets/architecture.svg" alt="AP2 Recurring Mandate Ledger Architecture" width="100%">
</p>

<p align="center">
  <a href="https://github.com/ejajmahmud/ap2-recurring-mandate-ledger/releases"><img src="https://img.shields.io/github/v/release/ejajmahmud/ap2-recurring-mandate-ledger?color=blue&label=version" alt="GitHub release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.9+-3776AB.svg?style=flat&logo=python&logoColor=white" alt="Python 3.9+"></a>
  <a href="https://github.com/ejajmahmud/ap2-recurring-mandate-ledger/actions"><img src="https://img.shields.io/badge/tests-passing-brightgreen.svg" alt="Tests"></a>
</p>

**AP2 Recurring Mandate Ledger** is a production-ready developer tool and connector: Enforces AP2 recurring mandates with HMAC-SHA256 verification, rolling caps, and revocations.

---

## 🚀 Problem Statement

Agent Payments Protocol (AP2) recurring subscription mandates authorize autonomous charges over time; without HMAC signature verification, merchant pinning, cadence intervals, rolling window spend caps, and revocation lists, compromised agents can drain accounts.

---

## ⚡ Architecture Flow

```mermaid
flowchart LR
    Mandate["AP2 Recurring Mandate"] --> Sig["HMAC-SHA256 Verifier"]
    Sig --> Store["Mandate & Revocation Ledger"]
    Charge["Charge Request"] --> Pin["Merchant & Currency Pin"]
    Pin --> Rev["Revocation & Expiry Gate"]
    Rev --> Cad["Cadence & Rolling Window Cap"]
    Cad --> Decision["ChargeDecision"]
```

---

## 📊 Performance Benchmarks

| Metric | Static API Key | Per-Charge Flag Only | AP2 Recurring Mandate Ledger | Improvement |
|---|---|---|---|---|
| Tampered Mandate Defense | None | Unsigned JSON | HMAC-SHA256 canonical check | **Cryptographic integrity** |
| Burst Drain Protection | Monthly batch alert | Max single charge only | Rolling N-day spend + cadence | **Real-time cap enforcement** |
| Instant Kill Switch | Rotate merchant keys | Slow cache TTL | Immediate mandate revocation | **Sub-ms charge halt** |

---

## 🛠️ Installation & Quickstart

```bash
pip install ap2_recurring_mandate_ledger
```

### Python API

```python
from ap2_recurring_mandate_ledger import Ap2MandateLedger, RecurringMandate, sign_mandate

secret = b"ap2-demo-secret"
mandate = RecurringMandate(
    mandate_id="mnd-100",
    user_id="usr-7",
    merchant_id="merch-cloud",
    currency="USD",
    max_charge_cents=2500,
    window_cap_cents=5000,
    window_days=30,
    min_interval_seconds=86400,
    expires_at=2000000,
)
signed = sign_mandate(mandate, secret)
ledger = Ap2MandateLedger(signing_secret=secret)
ledger.register_mandate(signed)
dec = ledger.authorize_charge("mnd-100", "chg-1", "merch-cloud", 2000, "USD", now=1000000)
print(dec.approved, dec.remaining_window_cents, dec.code)
```

### CLI Usage

```bash
ap2-recurring-mandate-ledger --help
```

---

## 📄 License

MIT License © 2026 Ejaj Mahmud
