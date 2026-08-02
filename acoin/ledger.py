"""In-memory, dependency-free double-entry ledger core."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from threading import RLock
from typing import Iterable
from uuid import uuid4


class LedgerError(RuntimeError):
    """Base error for ACoin ledger operations."""


class InsufficientFunds(LedgerError):
    """Raised when a wallet cannot fund a transfer."""


class Currency(StrEnum):
    NEO = "NEO"
    ESSENCE = "ESSENCE"


@dataclass(frozen=True, slots=True)
class Wallet:
    id: str
    owner_id: str
    label: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Entry:
    account_id: str
    currency: Currency
    amount: int


@dataclass(frozen=True, slots=True)
class Journal:
    id: str
    idempotency_key: str
    description: str
    entries: tuple[Entry, ...]
    created_at: datetime

    def validate(self) -> None:
        if not self.entries:
            raise LedgerError("A journal must contain at least one entry.")
        totals: dict[Currency, int] = {}
        for entry in self.entries:
            if entry.amount == 0:
                raise LedgerError("Journal entries cannot have zero amount.")
            totals[entry.currency] = totals.get(entry.currency, 0) + entry.amount
        unbalanced = {currency: total for currency, total in totals.items() if total != 0}
        if unbalanced:
            raise LedgerError(f"Journal is not balanced: {unbalanced}")


class Ledger:
    """Thread-safe in-memory ledger with idempotent posting."""

    TREASURY_ACCOUNT = "system:treasury"

    def __init__(self) -> None:
        self._wallets: dict[str, Wallet] = {}
        self._journals: list[Journal] = []
        self._journals_by_key: dict[str, Journal] = {}
        self._balances: dict[tuple[str, Currency], int] = {}
        self._lock = RLock()

    def create_wallet(self, owner_id: str, label: str = "Primary") -> Wallet:
        owner = owner_id.strip()
        if not owner:
            raise LedgerError("owner_id is required")
        wallet = Wallet(
            id=f"wallet:{uuid4()}",
            owner_id=owner,
            label=label.strip() or "Primary",
            created_at=datetime.now(timezone.utc),
        )
        with self._lock:
            self._wallets[wallet.id] = wallet
        return wallet

    def get_wallet(self, wallet_id: str) -> Wallet:
        try:
            return self._wallets[wallet_id]
        except KeyError as exc:
            raise LedgerError(f"Unknown wallet: {wallet_id}") from exc

    def list_wallets(self) -> tuple[Wallet, ...]:
        with self._lock:
            return tuple(self._wallets.values())

    def balance(self, account_id: str, currency: Currency) -> int:
        with self._lock:
            return self._balances.get((account_id, currency), 0)

    def wallet_balances(self, wallet_id: str) -> dict[Currency, int]:
        self.get_wallet(wallet_id)
        return {currency: self.balance(wallet_id, currency) for currency in Currency}

    def post(self, journal: Journal, *, allow_negative: Iterable[str] = ()) -> Journal:
        journal.validate()
        allowed = set(allow_negative)
        with self._lock:
            existing = self._journals_by_key.get(journal.idempotency_key)
            if existing is not None:
                if existing.entries != journal.entries or existing.description != journal.description:
                    raise LedgerError("Idempotency key was reused with different journal data.")
                return existing

            projected = dict(self._balances)
            for entry in journal.entries:
                key = (entry.account_id, entry.currency)
                projected[key] = projected.get(key, 0) + entry.amount

            for (account_id, currency), value in projected.items():
                if account_id not in allowed and account_id != self.TREASURY_ACCOUNT and value < 0:
                    raise InsufficientFunds(
                        f"Account {account_id} has insufficient {currency.value}: projected balance {value}."
                    )

            self._balances = projected
            self._journals.append(journal)
            self._journals_by_key[journal.idempotency_key] = journal
            return journal

    def mint(
        self,
        wallet_id: str,
        currency: Currency,
        amount: int,
        *,
        idempotency_key: str,
        description: str = "Mint",
    ) -> Journal:
        self.get_wallet(wallet_id)
        self._validate_amount(amount)
        return self.post(
            Journal(
                id=f"journal:{uuid4()}",
                idempotency_key=self._validate_key(idempotency_key),
                description=description,
                entries=(
                    Entry(self.TREASURY_ACCOUNT, currency, -amount),
                    Entry(wallet_id, currency, amount),
                ),
                created_at=datetime.now(timezone.utc),
            )
        )

    def transfer(
        self,
        source_wallet_id: str,
        destination_wallet_id: str,
        currency: Currency,
        amount: int,
        *,
        idempotency_key: str,
        description: str = "Transfer",
    ) -> Journal:
        self.get_wallet(source_wallet_id)
        self.get_wallet(destination_wallet_id)
        if source_wallet_id == destination_wallet_id:
            raise LedgerError("Source and destination wallets must differ.")
        self._validate_amount(amount)
        return self.post(
            Journal(
                id=f"journal:{uuid4()}",
                idempotency_key=self._validate_key(idempotency_key),
                description=description,
                entries=(
                    Entry(source_wallet_id, currency, -amount),
                    Entry(destination_wallet_id, currency, amount),
                ),
                created_at=datetime.now(timezone.utc),
            )
        )

    def journal_history(self, *, account_id: str | None = None) -> tuple[Journal, ...]:
        with self._lock:
            if account_id is None:
                return tuple(self._journals)
            return tuple(
                journal
                for journal in self._journals
                if any(entry.account_id == account_id for entry in journal.entries)
            )

    def audit(self) -> dict[str, int]:
        with self._lock:
            totals: dict[Currency, int] = {currency: 0 for currency in Currency}
            for (account_id, currency), balance in self._balances.items():
                del account_id
                totals[currency] += balance
            return {currency.value: total for currency, total in totals.items()}

    @staticmethod
    def _validate_amount(amount: int) -> None:
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise LedgerError("amount must be a positive integer in the currency's smallest unit")

    @staticmethod
    def _validate_key(value: str) -> str:
        key = value.strip()
        if not key:
            raise LedgerError("idempotency_key is required")
        return key
