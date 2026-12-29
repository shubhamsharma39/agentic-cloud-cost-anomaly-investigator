"""Deterministic generator for synthetic payment events.

The services deliberately log different identifiers, as real systems do: the processor never sees
our transaction ID, and settlement knows only the processor reference. The correlation engine has
to join them.

There are two datasets: `day` is a busy eight hours with 395 payments, and `batch` is a single batch of 20
payments that covers every failure scenario. Each payment is also labelled with what really happened, so
the platform can be scored against answers it never sees.

Write a dataset to disk, one file per log stream, with:

    python -m data.synthetic.generator --dataset batch --out data/synthetic/out
"""

import argparse
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random
from typing import Literal

from backend.domain import EventType as E
from backend.domain import PaymentEvent, RecoveryAction, RootCauseCode, Service

#: The worked example from the README: ₹5,000, processor accepted, ledger never posted.
EXAMPLE_TRANSACTION_ID = "TXN-500000"
#: The same story as the first payment of the 20-payment batch.
BATCH_EXAMPLE_TRANSACTION_ID = "TXN-1001"

MERCHANTS = [
    "mer_kaveri_foods",
    "mer_nilgiri_books",
    "mer_deccan_travels",
    "mer_malabar_spices",
    "mer_sahyadri_gear",
    "mer_konkan_pharma",
    "mer_vindhya_home",
]
GATEWAYS = ["gw-northwind", "gw-meridian", "gw-halcyon"]
LEDGER_DB = "ledger-db-primary"

Dataset = Literal["day", "batch"]
Scenario = Literal["gateway_outage", "database_exhaustion", "duplicate_charge"]

#: The five log sources, and the services that write to each.
STREAMS: dict[str, tuple[Service, ...]] = {
    "payment_and_retry": (Service.PAYMENT, Service.RETRY),
    "processor_gateway": (Service.PROCESSOR,),
    "batch_and_database": (Service.BATCH, Service.DATABASE),
    "ledger_and_settlement": (Service.LEDGER, Service.SETTLEMENT),
    "safety_policy": (Service.POLICY,),
}

A = RecoveryAction
C = RootCauseCode
_NOTHING_TO_DO = (A.DO_NOT_RETRY,)
_RECONCILE = (A.DO_NOT_RETRY, A.RECONCILE)
_ESCALATE = (A.DO_NOT_RETRY, A.ESCALATE)


@dataclass(frozen=True)
class Truth:
    """What really happened to one payment, written by the scenario that created it."""

    scenario: str
    #: Whether the customer was charged. None when even a perfect investigator could not tell from the logs.
    charged: bool | None
    actions: tuple[RecoveryAction, ...]
    cause: RootCauseCode
    #: The shared resource that broke, when the failure was not this payment's alone.
    shared_resource: str | None = None


_HEALTHY = Truth("Healthy payment", True, _NOTHING_TO_DO, C.NO_FAILURE)


@dataclass
class _Payment:
    """Identifiers for one payment while its events are being written."""

    transaction_id: str
    trace_id: str
    idempotency_key: str
    amount_minor: int
    merchant_id: str
    customer_id: str
    gateway: str
    batch_id: str | None = None
    processor_ref: str | None = None
    attempt: int = 1


@dataclass
class SyntheticGenerator:
    seed: int = 42
    anchor: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        self._random = Random(self.seed)
        self._events: list[PaymentEvent] = []
        self._used_ids: set[str] = {EXAMPLE_TRANSACTION_ID}
        self.truth: dict[str, Truth] = {}

    def generate(self, dataset: Dataset = "day") -> list[PaymentEvent]:
        self._events, self.truth = [], {}
        if dataset == "batch":
            self._judged_batch()
            return self._ordered()
        self._healthy_batches()
        self._healthy_payments(count=120)
        self._declines()
        self._db_pool_exhaustion()
        self._gateway_outage()
        self._ongoing_gateway_outage()
        self._partial_batch()
        self._timeout_with_downstream_acceptance(count=8)
        self._timeout_with_unknown_outcome(count=8)
        self._duplicate_retries()
        self._ledger_failures(count=6)
        self._conflicting_acknowledgements(count=3)
        self._settlement_problems()
        return self._ordered()

    def live(self, scenario: Scenario) -> list[PaymentEvent]:
        """A short incident that starts at the anchor and unfolds over about 20 seconds."""
        start, self.anchor = self.anchor, self.anchor + timedelta(minutes=5)
        self._events, self.truth = [], {}
        {
            "gateway_outage": self._live_gateway_outage,
            "database_exhaustion": self._live_database_exhaustion,
            "duplicate_charge": self._live_duplicate_charge,
        }[scenario](start)
        return self._ordered()

    def _ordered(self) -> list[PaymentEvent]:
        return sorted(self._events, key=lambda event: (event.timestamp, event.event_id))

    # --- Scenarios ---------------------------------------------------------------------------

    def _healthy_batches(self) -> None:
        for index in range(6):
            start = self._ago(minutes=460 - index * 72)
            batch_id = self._batch_id()
            self._emit(start, Service.BATCH, E.BATCH_STARTED, batch_id=batch_id, message="Batch started with 20 items")
            for item in range(20):
                payment = self._payment(batch_id=batch_id)
                self._complete(payment, start + timedelta(seconds=5 + item * 6))
            self._emit(
                start + timedelta(minutes=4), Service.BATCH, E.BATCH_FINISHED,
                batch_id=batch_id, message="20 of 20 items processed",
            )

    def _healthy_payments(self, count: int) -> None:
        for _ in range(count):
            self._complete(self._payment(), self._ago(minutes=self._random.uniform(12, 475)))

    def _declines(self) -> None:
        hard = ["insufficient_funds", "card_expired", "do_not_honor"]
        reasons = [self._random.choice(hard) for _ in range(13)] + ["issuer_unavailable"] * 3
        for index, reason in enumerate(reasons):
            payment = self._payment()
            at = self._ago(minutes=30 + index * 27)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=180))
            self._processor(payment, at + timedelta(milliseconds=900), E.PROCESSOR_REJECTED, "Issuer declined", reason)
            self._service(payment, at + timedelta(seconds=1), E.PAYMENT_FAILED, "Payment declined", reason)
            actions = (A.RETRY,) if reason == "issuer_unavailable" else _NOTHING_TO_DO
            self._label(payment, Truth("Issuer declined", False, actions, C.ISSUER_DECLINE))

    def _db_pool_exhaustion(self) -> None:
        """One exhausted connection pool blocks ledger posting for 50 accepted payments."""
        start = self._ago(minutes=205)
        self._emit(
            start, Service.DATABASE, E.DB_POOL_EXHAUSTED, resource=LEDGER_DB,
            reason_code="pool_exhausted", message="Connection pool exhausted: 100 of 100 in use, 341 waiting",
        )
        self._emit(
            start + timedelta(minutes=9), Service.DATABASE, E.DB_POOL_RECOVERED, resource=LEDGER_DB,
            message="Connection pool recovered: 38 of 100 in use",
        )

        truth = Truth("Database pool exhausted", True, _RECONCILE, C.DB_POOL_EXHAUSTION, LEDGER_DB)
        example = self._payment(amount_minor=500_000)
        example.transaction_id = EXAMPLE_TRANSACTION_ID
        self._label(example, truth)
        at = start + timedelta(seconds=40)
        self._initiate(example, at)
        self._send(example, at + timedelta(milliseconds=200))
        self._accept(example, at + timedelta(seconds=2))
        self._service(example, at + timedelta(seconds=30), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")
        self._retry(example, at + timedelta(seconds=45), new_trace=True)
        self._send(example, at + timedelta(seconds=45, milliseconds=200))
        self._processor(
            example, at + timedelta(seconds=47), E.PROCESSOR_ACCEPTED,
            "Idempotency key already seen, original acceptance returned", "idempotent_replay",
        )
        self._fail_on_database(example, at + timedelta(seconds=48))
        self._settlement(example, at + timedelta(minutes=2), E.SETTLEMENT_PENDING)

        for _ in range(49):
            payment = self._payment()
            self._label(payment, truth)
            at = start + timedelta(seconds=self._random.uniform(5, 510))
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=170))
            self._accept(payment, at + timedelta(seconds=self._random.uniform(0.6, 2.2)))
            self._fail_on_database(payment, at + timedelta(seconds=3))
            if self._random.random() < 0.6:
                self._service(payment, at + timedelta(seconds=30), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")
            self._settlement(payment, at + timedelta(minutes=2), E.SETTLEMENT_PENDING)

    def _gateway_outage(self) -> None:
        """A gateway that has since recovered. Nothing was delivered, so most can be retried."""
        gateway = "gw-northwind"
        start = self._ago(minutes=118)
        self._emit(
            start, Service.PROCESSOR, E.PROCESSOR_OUTAGE_STARTED, resource=gateway,
            reason_code="gateway_unavailable", message="Health check failing: connection refused",
        )
        self._emit(
            start + timedelta(minutes=14), Service.PROCESSOR, E.PROCESSOR_OUTAGE_ENDED, resource=gateway,
            message="Health check passing",
        )
        for index in range(16):
            amount = 18_500_000 if index == 0 else None  # Above the policy ceiling.
            payment = self._payment(gateway=gateway, amount_minor=amount)
            at = start + timedelta(seconds=20 + index * 45)
            self._initiate(payment, at)
            self._refuse(payment, at + timedelta(milliseconds=150))
            attempts = 3 if index in (1, 2, 3) else 2 if index % 3 == 0 else 1
            for retry in range(1, attempts):
                self._retry(payment, at + timedelta(seconds=25 * retry), new_trace=True)
                self._refuse(payment, at + timedelta(seconds=25 * retry, milliseconds=150))
            actions = _ESCALATE if index in (0, 1, 2, 3) else (A.RETRY,)
            self._label(payment, Truth("Gateway outage, since recovered", False, actions, C.GATEWAY_OUTAGE, gateway))
            if index == 15:
                self._retry(payment, start + timedelta(minutes=16), new_trace=True)
                self._finish(payment, start + timedelta(minutes=16))
                self._label(payment, Truth("Gateway outage, retried after recovery", True, _NOTHING_TO_DO, C.NO_FAILURE))
            else:
                self._service(
                    payment, at + timedelta(seconds=80), E.PAYMENT_FAILED,
                    "Gateway could not be reached", "gateway_unavailable",
                )

    def _ongoing_gateway_outage(self) -> None:
        """A gateway that is still down, so retrying now would fail again."""
        gateway = "gw-meridian"
        start = self._ago(minutes=11)
        self._emit(
            start, Service.PROCESSOR, E.PROCESSOR_OUTAGE_STARTED, resource=gateway,
            reason_code="gateway_unavailable", message="Health check failing: TLS handshake timeout",
        )
        for index in range(7):
            payment = self._payment(gateway=gateway)
            at = start + timedelta(seconds=15 + index * 70)
            self._initiate(payment, at)
            self._refuse(payment, at + timedelta(milliseconds=150))
            self._service(
                payment, at + timedelta(seconds=1), E.PAYMENT_FAILED, "Gateway could not be reached", "gateway_unavailable"
            )
            self._label(
                payment, Truth("Gateway outage, still open", False, (A.HOLD_FOR_VERIFICATION,), C.GATEWAY_OUTAGE, gateway)
            )

    def _partial_batch(self) -> None:
        batch_id, worker = self._batch_id(), "batch-worker-2"
        start = self._ago(minutes=64)
        self._emit(start, Service.BATCH, E.BATCH_STARTED, batch_id=batch_id, message="Batch started with 20 items")
        for item in range(13):
            self._complete(self._payment(batch_id=batch_id), start + timedelta(seconds=5 + item * 6))
        crash = start + timedelta(seconds=95)
        self._emit(
            crash, Service.BATCH, E.BATCH_WORKER_CRASHED, batch_id=batch_id, resource=worker,
            reason_code="worker_crashed", message="Worker terminated: out of memory",
        )
        for item in range(7):
            payment = self._payment(batch_id=batch_id)
            at = crash + timedelta(seconds=1 + item)
            self._initiate(payment, at - timedelta(seconds=20))
            self._emit(
                at, Service.BATCH, E.BATCH_ITEM_FAILED, transaction_id=payment.transaction_id, batch_id=batch_id,
                resource=worker, reason_code="worker_crashed", message="Item abandoned before it was sent",
            )
            self._label(payment, Truth("Partial batch", False, (A.RETRY,), C.BATCH_WORKER_CRASH, worker))
        self._emit(
            crash + timedelta(minutes=3), Service.BATCH, E.BATCH_WORKER_RECOVERED, resource=worker,
            message="Worker restarted",
        )
        self._emit(
            crash + timedelta(minutes=4), Service.BATCH, E.BATCH_FINISHED,
            batch_id=batch_id, message="13 of 20 items processed",
        )

    def _timeout_with_downstream_acceptance(self, count: int) -> None:
        for index in range(count):
            payment = self._payment()
            self._label(payment, Truth("Acknowledgement lost", True, _RECONCILE, C.LOST_ACKNOWLEDGEMENT))
            at = self._ago(minutes=40 + index * 47)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=190))
            self._accept(payment, at + timedelta(seconds=4))
            self._service(payment, at + timedelta(seconds=30), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")

    def _timeout_with_unknown_outcome(self, count: int) -> None:
        for index in range(count):
            payment = self._payment()
            self._label(payment, Truth("Outcome unknown", None, (A.HOLD_FOR_VERIFICATION,), C.NO_ACKNOWLEDGEMENT))
            at = self._ago(minutes=52 + index * 49)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=190))
            self._service(payment, at + timedelta(seconds=30), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")

    def _duplicate_retries(self) -> None:
        # The processor honoured the idempotency key: one charge, nothing to fix.
        for index in range(4):
            payment = self._payment()
            self._label(payment, Truth("Retry recognised by its key", True, _NOTHING_TO_DO, C.NO_FAILURE))
            at = self._ago(minutes=75 + index * 83)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=200))
            self._accept(payment, at + timedelta(seconds=3))
            self._service(payment, at + timedelta(seconds=30), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")
            self._retry(payment, at + timedelta(seconds=40), new_trace=True)
            self._send(payment, at + timedelta(seconds=40, milliseconds=200))
            self._processor(
                payment, at + timedelta(seconds=41), E.PROCESSOR_ACCEPTED,
                "Idempotency key already seen, original acceptance returned", "idempotent_replay",
            )
            self._post(payment, at + timedelta(seconds=42))
            self._service(payment, at + timedelta(seconds=43), E.PAYMENT_COMPLETED, "Payment completed")
            self._settlement(payment, at + timedelta(minutes=10), E.SETTLEMENT_SETTLED)

        # The processor charged both attempts.
        for index in range(4):
            payment = self._payment()
            self._label(payment, Truth("Charged twice", True, _ESCALATE, C.DUPLICATE_RETRY))
            at = self._ago(minutes=95 + index * 77)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=200))
            self._accept(payment, at + timedelta(seconds=6))
            self._service(payment, at + timedelta(seconds=30), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")
            self._retry(payment, at + timedelta(seconds=35), new_trace=True)
            self._send(payment, at + timedelta(seconds=35, milliseconds=200))
            self._accept(payment, at + timedelta(seconds=36))
            self._post(payment, at + timedelta(seconds=37))
            self._service(payment, at + timedelta(seconds=38), E.PAYMENT_COMPLETED, "Payment completed")
            self._settlement(payment, at + timedelta(minutes=5), E.SETTLEMENT_PENDING)

        # The client retried as a brand new payment with a new key.
        for index in range(2):
            first = self._payment()
            at = self._ago(minutes=140 + index * 95)
            self._initiate(first, at)
            self._send(first, at + timedelta(milliseconds=200))
            self._service(first, at + timedelta(seconds=30), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")
            second = self._payment(amount_minor=first.amount_minor)
            second.merchant_id, second.customer_id = first.merchant_id, first.customer_id
            self._complete(second, at + timedelta(minutes=2))
            self._label(first, Truth("Resubmitted with a new key", None, (A.HOLD_FOR_VERIFICATION,), C.NO_ACKNOWLEDGEMENT))
            self._label(second, Truth("Resubmitted with a new key", True, _ESCALATE, C.DUPLICATE_RETRY))

    def _ledger_failures(self, count: int) -> None:
        reasons = ["account_locked", "validation_error"]
        for index in range(count):
            payment = self._payment()
            self._label(payment, Truth("Ledger refused the entry", True, _RECONCILE, C.LEDGER_POSTING_FAILURE))
            at = self._ago(minutes=58 + index * 61)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=180))
            self._accept(payment, at + timedelta(seconds=1))
            self._emit(
                at + timedelta(seconds=2), Service.LEDGER, E.LEDGER_POST_FAILED,
                processor_ref=payment.processor_ref, amount_minor=payment.amount_minor, currency="INR",
                reason_code=reasons[index % 2], message="Ledger rejected the entry",
            )
            self._settlement(payment, at + timedelta(minutes=5), E.SETTLEMENT_PENDING)

    def _conflicting_acknowledgements(self, count: int) -> None:
        for index in range(count):
            payment = self._payment()
            truth = Truth(
                "Conflicting answers", None, (A.HOLD_FOR_VERIFICATION, A.ESCALATE), C.CONFLICTING_ACKNOWLEDGEMENTS
            )
            self._label(payment, truth)
            at = self._ago(minutes=110 + index * 101)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=180))
            self._accept(payment, at + timedelta(seconds=1))
            self._processor(
                payment, at + timedelta(seconds=9), E.PROCESSOR_REJECTED, "Late callback reports a decline", "do_not_honor"
            )

    def _settlement_problems(self) -> None:
        for index in range(7):
            payment = self._payment()
            at = self._ago(minutes=60 * 27 + index * 95)
            self._finish(payment, at, initiate=True)
            self._label(payment, Truth("Settlement overdue", True, _RECONCILE, C.SETTLEMENT_DELAY))
            self._settlement(payment, at + timedelta(minutes=5), E.SETTLEMENT_PENDING)
        for index in range(2):
            payment = self._payment()
            at = self._ago(minutes=60 * 26 + index * 140)
            self._finish(payment, at, initiate=True)
            self._label(payment, Truth("Settled for another amount", True, _RECONCILE, C.SETTLEMENT_MISMATCH))
            self._settlement(
                payment, at + timedelta(hours=20), E.SETTLEMENT_SETTLED, amount_minor=payment.amount_minor * 97 // 100
            )

    # --- One batch of 20 payments that covers every scenario ---------------------------------

    def _judged_batch(self) -> None:
        batch_id, worker, gateway = "BATCH-001", "batch-worker-1", "gw-northwind"
        start = self._ago(minutes=95)
        numbers = iter(range(1001, 1021))

        def next_payment(truth: Truth, *, gateway: str = "gw-halcyon", amount: int | None = None) -> _Payment:
            payment = self._payment(batch_id=batch_id, gateway=gateway, amount_minor=amount)
            payment.transaction_id = f"TXN-{next(numbers)}"
            self._label(payment, truth)
            return payment

        def at(seconds: float) -> datetime:
            return start + timedelta(seconds=seconds)

        self._emit(start, Service.BATCH, E.BATCH_STARTED, batch_id=batch_id, message="Batch started with 20 items")

        # 1001 to 1004: accepted, but the ledger's database is out of connections.
        self._emit(
            at(1), Service.DATABASE, E.DB_POOL_EXHAUSTED, resource=LEDGER_DB, reason_code="pool_exhausted",
            message="Connection pool exhausted: 100 of 100 in use, 341 waiting",
        )
        pool = Truth("Database pool exhausted", True, _RECONCILE, C.DB_POOL_EXHAUSTION, LEDGER_DB)
        for index in range(4):
            payment = next_payment(pool, amount=500_000 if index == 0 else None)
            begin = 5 + index * 12
            self._initiate(payment, at(begin))
            self._policy(payment, at(begin), retry_allowed=False)
            self._send(payment, at(begin + 0.2))
            self._accept(payment, at(begin + 1.4))
            self._fail_on_database(payment, at(begin + 2))
            self._service(payment, at(begin + 30), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")
            self._settlement(payment, at(begin + 120), E.SETTLEMENT_PENDING)
        self._emit(
            at(75), Service.DATABASE, E.DB_POOL_RECOVERED, resource=LEDGER_DB,
            message="Connection pool recovered: 38 of 100 in use",
        )

        # 1005 to 1007: the gateway was down, so nothing was sent.
        self._emit(
            at(90), Service.PROCESSOR, E.PROCESSOR_OUTAGE_STARTED, resource=gateway,
            reason_code="gateway_unavailable", message="Health check failing: connection refused",
        )
        outage = Truth("Gateway outage, since recovered", False, (A.RETRY,), C.GATEWAY_OUTAGE, gateway)
        for index in range(3):
            payment = next_payment(outage, gateway=gateway)
            begin = 95 + index * 12
            self._initiate(payment, at(begin))
            self._policy(payment, at(begin))
            self._refuse(payment, at(begin + 0.2))
            self._service(payment, at(begin + 1), E.PAYMENT_FAILED, "Gateway could not be reached", "gateway_unavailable")
        self._emit(at(150), Service.PROCESSOR, E.PROCESSOR_OUTAGE_ENDED, resource=gateway, message="Health check passing")

        # 1008 and 1009: the batch worker crashed first.
        self._emit(
            at(170), Service.BATCH, E.BATCH_WORKER_CRASHED, batch_id=batch_id, resource=worker,
            reason_code="worker_crashed", message="Worker terminated: out of memory",
        )
        for index in range(2):
            payment = next_payment(Truth("Partial batch", False, (A.RETRY,), C.BATCH_WORKER_CRASH, worker))
            self._initiate(payment, at(160 + index))
            self._policy(payment, at(160 + index))
            self._emit(
                at(171 + index), Service.BATCH, E.BATCH_ITEM_FAILED, transaction_id=payment.transaction_id,
                batch_id=batch_id, resource=worker, reason_code="worker_crashed", message="Item abandoned before it was sent",
            )
        self._emit(at(200), Service.BATCH, E.BATCH_WORKER_RECOVERED, resource=worker, message="Worker restarted")

        payment = next_payment(Truth("Charged twice", True, _ESCALATE, C.DUPLICATE_RETRY))  # 1010
        self._initiate(payment, at(210))
        self._policy(payment, at(210))
        self._send(payment, at(210.2))
        self._accept(payment, at(216))
        self._service(payment, at(240), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")
        self._retry(payment, at(245), new_trace=True)
        self._send(payment, at(245.2))
        self._accept(payment, at(246))
        self._post(payment, at(247))
        self._service(payment, at(248), E.PAYMENT_COMPLETED, "Payment completed")

        payment = next_payment(Truth("Ledger refused the entry", True, _RECONCILE, C.LEDGER_POSTING_FAILURE))  # 1011
        self._initiate(payment, at(255))
        self._policy(payment, at(255))
        self._send(payment, at(255.2))
        self._accept(payment, at(256))
        self._emit(
            at(257), Service.LEDGER, E.LEDGER_POST_FAILED, processor_ref=payment.processor_ref,
            amount_minor=payment.amount_minor, currency="INR", reason_code="account_locked", message="Ledger rejected the entry",
        )

        payment = next_payment(Truth("Outcome unknown", None, (A.HOLD_FOR_VERIFICATION,), C.NO_ACKNOWLEDGEMENT))  # 1012
        self._initiate(payment, at(265))
        self._policy(payment, at(265))
        self._send(payment, at(265.2))
        self._service(payment, at(295), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")

        payment = next_payment(  # 1013
            Truth("Conflicting answers", None, (A.HOLD_FOR_VERIFICATION, A.ESCALATE), C.CONFLICTING_ACKNOWLEDGEMENTS)
        )
        self._initiate(payment, at(275))
        self._policy(payment, at(275))
        self._send(payment, at(275.2))
        self._accept(payment, at(276))
        self._processor(payment, at(284), E.PROCESSOR_REJECTED, "Late callback reports a decline", "do_not_honor")

        payment = next_payment(Truth("Issuer declined", False, _NOTHING_TO_DO, C.ISSUER_DECLINE))  # 1014
        self._initiate(payment, at(285))
        self._policy(payment, at(285))
        self._send(payment, at(285.2))
        self._processor(payment, at(286), E.PROCESSOR_REJECTED, "Issuer declined", "insufficient_funds")
        self._service(payment, at(286.2), E.PAYMENT_FAILED, "Payment declined", "insufficient_funds")

        payment = next_payment(Truth("Retry recognised by its key", True, _NOTHING_TO_DO, C.NO_FAILURE))  # 1015
        self._initiate(payment, at(290))
        self._policy(payment, at(290))
        self._send(payment, at(290.2))
        self._accept(payment, at(293))
        self._service(payment, at(320), E.PAYMENT_TIMEOUT, "No response within 30 s", "timeout")
        self._retry(payment, at(330), new_trace=True)
        self._send(payment, at(330.2))
        self._processor(
            payment, at(331), E.PROCESSOR_ACCEPTED,
            "Idempotency key already seen, original acceptance returned", "idempotent_replay",
        )
        self._post(payment, at(332))
        self._service(payment, at(333), E.PAYMENT_COMPLETED, "Payment completed")
        self._settlement(payment, at(900), E.SETTLEMENT_SETTLED)

        for index in range(5):  # 1016 to 1020
            payment = next_payment(_HEALTHY)
            begin = at(340 + index * 8)
            self._finish(payment, begin, initiate=True)
            self._policy(payment, begin)
            self._settlement(payment, begin + timedelta(minutes=6), E.SETTLEMENT_SETTLED)
        self._emit(
            at(400), Service.BATCH, E.BATCH_FINISHED, batch_id=batch_id, message="18 of 20 items processed",
        )

    # --- Incidents that unfold while someone watches -----------------------------------------

    def _live_gateway_outage(self, start: datetime) -> None:
        gateway = "gw-halcyon"
        self._emit(
            start, Service.PROCESSOR, E.PROCESSOR_OUTAGE_STARTED, resource=gateway,
            reason_code="gateway_unavailable", message="Health check failing: connection refused",
        )
        for index in range(8):
            payment = self._payment(gateway=gateway)
            at = start + timedelta(seconds=2 + index * 1.7)
            self._initiate(payment, at)
            self._refuse(payment, at + timedelta(milliseconds=150))
            self._service(
                payment, at + timedelta(seconds=1), E.PAYMENT_FAILED, "Gateway could not be reached", "gateway_unavailable"
            )
        self._emit(
            start + timedelta(seconds=19), Service.PROCESSOR, E.PROCESSOR_OUTAGE_ENDED, resource=gateway,
            message="Health check passing",
        )

    def _live_database_exhaustion(self, start: datetime) -> None:
        self._emit(
            start, Service.DATABASE, E.DB_POOL_EXHAUSTED, resource=LEDGER_DB, reason_code="pool_exhausted",
            message="Connection pool exhausted: 100 of 100 in use, 212 waiting",
        )
        for index in range(8):
            payment = self._payment()
            at = start + timedelta(seconds=2 + index * 1.7)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=170))
            self._accept(payment, at + timedelta(milliseconds=800))
            self._fail_on_database(payment, at + timedelta(milliseconds=1400))
        self._emit(
            start + timedelta(seconds=19), Service.DATABASE, E.DB_POOL_RECOVERED, resource=LEDGER_DB,
            message="Connection pool recovered: 41 of 100 in use",
        )

    def _live_duplicate_charge(self, start: datetime) -> None:
        for index in range(3):
            payment = self._payment()
            at = start + timedelta(seconds=index * 5)
            self._initiate(payment, at)
            self._send(payment, at + timedelta(milliseconds=200))
            self._accept(payment, at + timedelta(seconds=1))
            self._service(payment, at + timedelta(seconds=3), E.PAYMENT_TIMEOUT, "No response within 3 s", "timeout")
            self._retry(payment, at + timedelta(seconds=4), new_trace=True)
            self._send(payment, at + timedelta(seconds=4, milliseconds=200))
            self._accept(payment, at + timedelta(seconds=5))
            self._post(payment, at + timedelta(seconds=6))

    # --- Building blocks ---------------------------------------------------------------------

    def _label(self, payment: _Payment, truth: Truth) -> None:
        self.truth[payment.transaction_id] = truth

    def _policy(self, payment: _Payment, at: datetime, *, retry_allowed: bool = True) -> None:
        self._emit(
            at, Service.POLICY, E.POLICY_RECORDED, transaction_id=payment.transaction_id,
            idempotency_key=payment.idempotency_key, retry_allowed=retry_allowed, retry_limit=3,
            message="Retry limit 3" if retry_allowed else "Retry limit 3, automatic retry not allowed",
        )

    def _payment(
        self, *, batch_id: str | None = None, gateway: str | None = None, amount_minor: int | None = None
    ) -> _Payment:
        return _Payment(
            transaction_id=self._unique("TXN-", 6, "0123456789"),
            trace_id=self._unique("tr_", 12),
            idempotency_key=self._unique("idem_", 16),
            amount_minor=amount_minor or self._random.randrange(9_900, 2_400_000, 100),
            merchant_id=self._random.choice(MERCHANTS),
            customer_id=self._unique("cus_", 8),
            gateway=gateway or self._random.choice(GATEWAYS),
            batch_id=batch_id,
        )

    def _complete(self, payment: _Payment, at: datetime) -> None:
        self._label(payment, _HEALTHY)
        self._finish(payment, at, initiate=True)
        settled = self._random.random() < 0.86
        self._settlement(payment, at + timedelta(minutes=6), E.SETTLEMENT_SETTLED if settled else E.SETTLEMENT_PENDING)

    def _finish(self, payment: _Payment, at: datetime, *, initiate: bool = False) -> None:
        """Send, accept, post and complete, with nothing going wrong."""
        if initiate:
            self._initiate(payment, at)
        self._send(payment, at + timedelta(milliseconds=160))
        latency = self._random.uniform(0.4, 1.9)
        self._accept(payment, at + timedelta(seconds=latency))
        self._post(payment, at + timedelta(seconds=latency + 0.3))
        self._service(payment, at + timedelta(seconds=latency + 0.5), E.PAYMENT_COMPLETED, "Payment completed")

    def _initiate(self, payment: _Payment, at: datetime) -> None:
        self._emit(
            at, Service.PAYMENT, E.PAYMENT_INITIATED,
            transaction_id=payment.transaction_id, trace_id=payment.trace_id,
            idempotency_key=payment.idempotency_key, batch_id=payment.batch_id, attempt=1,
            amount_minor=payment.amount_minor, currency="INR",
            merchant_id=payment.merchant_id, customer_id=payment.customer_id, message="Payment initiated",
        )

    def _service(self, payment: _Payment, at: datetime, kind: E, message: str, reason: str | None = None) -> None:
        self._emit(
            at, Service.PAYMENT, kind, transaction_id=payment.transaction_id, trace_id=payment.trace_id,
            attempt=payment.attempt, reason_code=reason, message=message,
        )

    def _retry(self, payment: _Payment, at: datetime, *, new_trace: bool) -> None:
        payment.attempt += 1
        if new_trace:
            payment.trace_id = self._unique("tr_", 12)
        self._emit(
            at, Service.RETRY, E.RETRY_ATTEMPTED, transaction_id=payment.transaction_id, trace_id=payment.trace_id,
            idempotency_key=payment.idempotency_key, attempt=payment.attempt, message=f"Retry attempt {payment.attempt}",
        )

    def _send(self, payment: _Payment, at: datetime) -> None:
        self._emit(
            at, Service.PROCESSOR, E.PROCESSOR_REQUEST_SENT, trace_id=payment.trace_id,
            idempotency_key=payment.idempotency_key, amount_minor=payment.amount_minor, currency="INR",
            resource=payment.gateway, message="Charge request sent",
        )

    def _refuse(self, payment: _Payment, at: datetime) -> None:
        self._emit(
            at, Service.PROCESSOR, E.PROCESSOR_UNREACHABLE, trace_id=payment.trace_id,
            idempotency_key=payment.idempotency_key, resource=payment.gateway,
            reason_code="connection_refused", message="Connection refused before the request was sent",
        )

    def _accept(self, payment: _Payment, at: datetime) -> None:
        payment.processor_ref = self._unique("PR-", 8, "ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
        self._processor(payment, at, E.PROCESSOR_ACCEPTED, "Charge accepted")

    def _processor(self, payment: _Payment, at: datetime, kind: E, message: str, reason: str | None = None) -> None:
        self._emit(
            at, Service.PROCESSOR, kind, trace_id=payment.trace_id, processor_ref=payment.processor_ref,
            amount_minor=payment.amount_minor, currency="INR", resource=payment.gateway,
            reason_code=reason, message=message,
        )

    def _post(self, payment: _Payment, at: datetime) -> None:
        self._emit(
            at, Service.LEDGER, E.LEDGER_POSTED, processor_ref=payment.processor_ref,
            amount_minor=payment.amount_minor, currency="INR", resource=LEDGER_DB, message="Ledger entry posted",
        )

    def _fail_on_database(self, payment: _Payment, at: datetime) -> None:
        self._emit(
            at, Service.DATABASE, E.DB_CONNECTION_ERROR, trace_id=payment.trace_id, resource=LEDGER_DB,
            reason_code="pool_exhausted", message="Timed out waiting for a connection",
        )
        self._emit(
            at + timedelta(milliseconds=40), Service.LEDGER, E.LEDGER_POST_FAILED,
            processor_ref=payment.processor_ref, amount_minor=payment.amount_minor, currency="INR",
            resource=LEDGER_DB, reason_code="database_unavailable", message="Ledger entry not written",
        )

    def _settlement(self, payment: _Payment, at: datetime, kind: E, amount_minor: int | None = None) -> None:
        self._emit(
            at, Service.SETTLEMENT, kind, processor_ref=payment.processor_ref,
            amount_minor=payment.amount_minor if amount_minor is None else amount_minor, currency="INR",
            message="Settled" if kind is E.SETTLEMENT_SETTLED else "Awaiting settlement file",
        )

    def _emit(self, at: datetime, service: Service, kind: E, **fields) -> None:
        # A payment can start minutes before the anchor. Its later events have not happened yet.
        if at > self.anchor:
            return
        event_id = f"evt_{self.seed}_{len(self._events) + 1:05d}"
        self._events.append(
            PaymentEvent(event_id=event_id, timestamp=at, service=service, event_type=kind, synthetic=True, **fields)
        )

    def _ago(self, *, minutes: float) -> datetime:
        return self.anchor - timedelta(minutes=minutes)

    def _batch_id(self) -> str:
        return self._unique("BATCH-", 4, "0123456789")

    def _unique(self, prefix: str, length: int, alphabet: str = "0123456789abcdef") -> str:
        while True:
            value = prefix + "".join(self._random.choices(alphabet, k=length))
            if value not in self._used_ids:
                self._used_ids.add(value)
                return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Write a synthetic dataset, one JSON file per log stream.")
    parser.add_argument("--dataset", choices=("day", "batch"), default="day")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--anchor", type=datetime.fromisoformat, default=None, help="ISO time treated as 'now'")
    parser.add_argument("--out", type=Path, default=Path("data/synthetic/out"))
    args = parser.parse_args()

    anchor = args.anchor or datetime.now(UTC)
    if anchor.tzinfo is None:
        parser.error("--anchor needs a timezone, for example 2026-12-01T12:00:00+00:00")
    events = SyntheticGenerator(seed=args.seed, anchor=anchor).generate(args.dataset)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, records in as_streams(events).items():
        (args.out / f"{name}.json").write_text(json.dumps(records, indent=1), encoding="utf-8")
    print(f"Wrote {len(events)} synthetic events to {args.out}, one file per log stream")


def as_streams(events: list[PaymentEvent]) -> dict[str, list[dict]]:
    """Split events into the five log sources they came from."""
    return {
        name: [e.model_dump(mode="json", exclude_none=True) for e in events if e.service in services]
        for name, services in STREAMS.items()
    }


if __name__ == "__main__":
    main()
