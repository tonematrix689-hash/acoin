"""Command-line demonstration for the ACoin ledger."""

from __future__ import annotations

from .ledger import Currency, Ledger


def main() -> int:
    ledger = Ledger()
    founder = ledger.create_wallet("founder", "Founder Wallet")
    marketplace = ledger.create_wallet("marketplace", "Marketplace Wallet")

    ledger.mint(founder.id, Currency.NEO, 1_000, idempotency_key="demo-mint-neo")
    ledger.mint(founder.id, Currency.ESSENCE, 250, idempotency_key="demo-mint-essence")
    ledger.transfer(
        founder.id,
        marketplace.id,
        Currency.NEO,
        125,
        idempotency_key="demo-purchase-1",
        description="Demonstration marketplace purchase",
    )

    print("ACoin ledger demonstration")
    print(f"Founder NEO: {ledger.balance(founder.id, Currency.NEO)}")
    print(f"Founder Essence: {ledger.balance(founder.id, Currency.ESSENCE)}")
    print(f"Marketplace NEO: {ledger.balance(marketplace.id, Currency.NEO)}")
    print(f"Audit totals: {ledger.audit()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
