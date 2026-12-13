"""SQLite FinTech Ledger Repository with deterministic seeding and idempotency."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from cardguard.config import get_settings
from cardguard.domain.schemas import (
    CardAccount,
    CardStatus,
    CustomerProfile,
    DisputeCase,
    DisputeReason,
    HITLApprovalRequest,
    InvoiceSummary,
    LimitIncreaseRequest,
    RiskLevel,
    TransactionRecord,
    TransactionStatus,
)


class CardGuardRepository:
    """Persistent repository for customers, cards, invoices, transactions, disputes, and HITL."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or get_settings().database_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS customers (
                    customer_id TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    segment TEXT NOT NULL,
                    credit_score INTEGER NOT NULL,
                    monthly_income_brl REAL NOT NULL,
                    account_tenure_months INTEGER NOT NULL,
                    overdue_days INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS cards (
                    card_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    last4 TEXT NOT NULL,
                    brand TEXT NOT NULL,
                    status TEXT NOT NULL,
                    credit_limit_brl REAL NOT NULL,
                    available_limit_brl REAL NOT NULL,
                    due_day INTEGER NOT NULL,
                    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
                );

                CREATE TABLE IF NOT EXISTS transactions (
                    tx_id TEXT PRIMARY KEY,
                    card_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    merchant_name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    amount_brl REAL NOT NULL,
                    tx_date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    is_online INTEGER NOT NULL DEFAULT 0,
                    city TEXT NOT NULL,
                    fraud_flag_score REAL NOT NULL DEFAULT 0.05
                );

                CREATE TABLE IF NOT EXISTS invoices (
                    invoice_id TEXT PRIMARY KEY,
                    card_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    reference_month TEXT NOT NULL,
                    total_amount_brl REAL NOT NULL,
                    minimum_payment_brl REAL NOT NULL,
                    due_date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    barcode_masked TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS disputes (
                    dispute_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    tx_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    amount_brl REAL NOT NULL,
                    provisional_credit_brl REAL NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS limit_requests (
                    request_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    card_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    previous_limit_brl REAL NOT NULL,
                    requested_limit_brl REAL NOT NULL,
                    approved_limit_brl REAL NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS hitl_approvals (
                    approval_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    summary_pt TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reviewer_note TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def seed_demo_data(self, force_reset: bool = False) -> dict[str, int]:
        """Idempotently seed realistic FinTech card profiles and edge-case transactions."""
        with self._connect() as conn:
            if force_reset:
                for table in (
                    "audit_events",
                    "hitl_approvals",
                    "limit_requests",
                    "disputes",
                    "invoices",
                    "transactions",
                    "cards",
                    "customers",
                ):
                    conn.execute(f"DELETE FROM {table}")

            existing = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
            if existing > 0 and not force_reset:
                return {"customers": existing, "seeded": 0}

            customers = [
                ("CUST-001", "Ana Beatriz Silva", "BLACK", 820, 14500.0, 28, 0),
                ("CUST-002", "Carlos Eduardo Rocha", "GOLD", 690, 6200.0, 14, 12),
                ("CUST-003", "Mariana Costa Mendes", "STANDARD", 590, 3800.0, 4, 0),
            ]
            conn.executemany(
                """
                INSERT OR REPLACE INTO customers
                (customer_id, full_name, segment, credit_score, monthly_income_brl,
                 account_tenure_months, overdue_days)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                customers,
            )

            cards = [
                ("CARD-101", "CUST-001", "4821", "VISA", "ACTIVE", 15000.0, 9450.50, 10),
                ("CARD-201", "CUST-002", "7734", "MASTERCARD", "ACTIVE", 5000.0, 1120.00, 15),
                ("CARD-301", "CUST-003", "9102", "VISA", "TEMP_LOCKED", 2500.0, 2100.00, 5),
            ]
            conn.executemany(
                """
                INSERT OR REPLACE INTO cards
                (card_id, customer_id, last4, brand, status, credit_limit_brl,
                 available_limit_brl, due_day)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                cards,
            )

            transactions = [
                # CUST-001: Recent suspicious online charge (eligible for dispute + provisional)
                (
                    "TX-9001",
                    "CARD-101",
                    "CUST-001",
                    "IMPORTADOS EXPRESS LTDA",
                    "ELECTRONICS",
                    890.00,
                    "2026-12-10",
                    "POSTED",
                    1,
                    "Miami",
                    0.91,
                ),
                # CUST-001: High-value charge (eligible, no auto provisional credit > R$ 1500)
                (
                    "TX-9002",
                    "CARD-101",
                    "CUST-001",
                    "LUXURY AIRLINES INTL",
                    "TRAVEL",
                    3200.00,
                    "2026-12-08",
                    "POSTED",
                    1,
                    "São Paulo",
                    0.42,
                ),
                # CUST-001: Expired > 90 days transaction (edge case: ineligible)
                (
                    "TX-9003",
                    "CARD-101",
                    "CUST-001",
                    "LOJA ANTIGA COMERCIO",
                    "RETAIL",
                    450.00,
                    "2026-08-01",
                    "POSTED",
                    0,
                    "São Paulo",
                    0.08,
                ),
                # CUST-001: Pending transaction (edge case: ineligible until posted)
                (
                    "TX-9004",
                    "CARD-101",
                    "CUST-001",
                    "RESTAURANTE BISTRO",
                    "DINING",
                    185.50,
                    "2026-12-12",
                    "PENDING",
                    0,
                    "São Paulo",
                    0.03,
                ),
                # CUST-001: Normal grocery
                (
                    "TX-9005",
                    "CARD-101",
                    "CUST-001",
                    "SUPERMERCADO VERDE",
                    "GROCERIES",
                    624.00,
                    "2026-12-05",
                    "POSTED",
                    0,
                    "São Paulo",
                    0.02,
                ),
                # CUST-002: Overdue customer with duplicate charge
                (
                    "TX-9101",
                    "CARD-201",
                    "CUST-002",
                    "STREAMING PLUS BR",
                    "SUBSCRIPTION",
                    59.90,
                    "2026-12-09",
                    "POSTED",
                    1,
                    "Curitiba",
                    0.35,
                ),
                # CUST-003: Temp locked card customer
                (
                    "TX-9201",
                    "CARD-301",
                    "CUST-003",
                    "FARMACIA CENTRAL",
                    "HEALTH",
                    142.30,
                    "2026-12-04",
                    "POSTED",
                    0,
                    "Belo Horizonte",
                    0.04,
                ),
            ]
            conn.executemany(
                """
                INSERT OR REPLACE INTO transactions
                (tx_id, card_id, customer_id, merchant_name, category, amount_brl,
                 tx_date, status, is_online, city, fraud_flag_score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                transactions,
            )

            invoices = [
                (
                    "INV-101-202612",
                    "CARD-101",
                    "CUST-001",
                    "2026-12",
                    5549.50,
                    832.42,
                    "2026-12-20",
                    "OPEN",
                    "34191.79001 01043.510047 91020.150008 4 ****0000554950",
                ),
                (
                    "INV-201-202612",
                    "CARD-201",
                    "CUST-002",
                    "2026-12",
                    3880.00,
                    582.00,
                    "2026-12-01",
                    "OVERDUE",
                    "34191.79001 01043.510047 91020.150008 9 ****0000388000",
                ),
                (
                    "INV-301-202612",
                    "CARD-301",
                    "CUST-003",
                    "2026-12",
                    400.00,
                    60.00,
                    "2026-12-25",
                    "OPEN",
                    "34191.79001 01043.510047 91020.150008 2 ****0000040000",
                ),
            ]
            conn.executemany(
                """
                INSERT OR REPLACE INTO invoices
                (invoice_id, card_id, customer_id, reference_month, total_amount_brl,
                 minimum_payment_brl, due_date, status, barcode_masked)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                invoices,
            )
            return {
                "customers": len(customers),
                "cards": len(cards),
                "transactions": len(transactions),
                "invoices": len(invoices),
                "seeded": 1,
            }

    def list_customers(self) -> list[CustomerProfile]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM customers ORDER BY customer_id").fetchall()
            return [CustomerProfile(**dict(r)) for r in rows]

    def get_customer(self, customer_id: str) -> CustomerProfile | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM customers WHERE customer_id = ?", (customer_id,)
            ).fetchone()
            return CustomerProfile(**dict(row)) if row else None

    def get_card_by_customer(self, customer_id: str) -> CardAccount | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM cards WHERE customer_id = ? LIMIT 1", (customer_id,)
            ).fetchone()
            return CardAccount(**dict(row)) if row else None

    def get_invoice(
        self, customer_id: str, reference_month: str | None = None
    ) -> InvoiceSummary | None:
        with self._connect() as conn:
            if reference_month:
                row = conn.execute(
                    """
                    SELECT * FROM invoices
                    WHERE customer_id = ? AND reference_month = ?
                    """,
                    (customer_id, reference_month),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM invoices
                    WHERE customer_id = ?
                    ORDER BY reference_month DESC LIMIT 1
                    """,
                    (customer_id,),
                ).fetchone()
            if not row:
                return None
            data = dict(row)
            data["due_date"] = date.fromisoformat(data["due_date"])
            return InvoiceSummary(**data)

    def search_transactions(
        self,
        customer_id: str,
        merchant_query: str | None = None,
        min_amount_brl: float | None = None,
        only_suspicious: bool = False,
        limit: int = 10,
    ) -> list[TransactionRecord]:
        clauses = ["customer_id = ?"]
        params: list[Any] = [customer_id]

        if merchant_query:
            clauses.append("UPPER(merchant_name) LIKE ?")
            params.append(f"%{merchant_query.upper()}%")
        if min_amount_brl is not None:
            clauses.append("amount_brl >= ?")
            params.append(min_amount_brl)
        if only_suspicious:
            clauses.append("fraud_flag_score >= 0.30")

        sql = (
            f"SELECT * FROM transactions WHERE {' AND '.join(clauses)} "
            "ORDER BY tx_date DESC LIMIT ?"
        )
        params.append(max(1, min(limit, 25)))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["tx_date"] = date.fromisoformat(d["tx_date"])
                d["is_online"] = bool(d["is_online"])
                result.append(TransactionRecord(**d))
            return result

    def get_transaction(self, customer_id: str, tx_id: str) -> TransactionRecord | None:
        """Fetch transaction strictly scoped to customer_id (prevents IDOR)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM transactions WHERE tx_id = ? AND customer_id = ?",
                (tx_id, customer_id),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["tx_date"] = date.fromisoformat(d["tx_date"])
            d["is_online"] = bool(d["is_online"])
            return TransactionRecord(**d)

    def set_card_lock(self, customer_id: str, lock: bool) -> CardAccount | None:
        """Toggle temporary card lock (reversible MEDIUM-risk action)."""
        card = self.get_card_by_customer(customer_id)
        if not card or card.status == CardStatus.PERMANENTLY_BLOCKED:
            return card
        new_status = CardStatus.TEMP_LOCKED if lock else CardStatus.ACTIVE
        with self._connect() as conn:
            conn.execute(
                "UPDATE cards SET status = ? WHERE card_id = ? AND customer_id = ?",
                (new_status.value, card.card_id, customer_id),
            )
            self._log_audit(
                conn,
                customer_id,
                "CARD_TEMP_LOCK" if lock else "CARD_UNLOCK",
                {"card_id": card.card_id, "new_status": new_status.value},
            )
        return self.get_card_by_customer(customer_id)

    def create_dispute_idempotent(
        self,
        customer_id: str,
        tx_id: str,
        reason: DisputeReason,
        provisional_credit_brl: float,
        idempotency_key: str,
    ) -> tuple[DisputeCase, bool]:
        """Idempotently open a dispute case. Returns (DisputeCase, created_new)."""
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM disputes WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if existing:
                d = dict(existing)
                d["created_at"] = datetime.fromisoformat(d["created_at"])
                return DisputeCase(**d), False

            tx_row = conn.execute(
                "SELECT amount_brl FROM transactions WHERE tx_id = ? AND customer_id = ?",
                (tx_id, customer_id),
            ).fetchone()
            if not tx_row:
                raise ValueError(f"Transação {tx_id} não encontrada para o cliente autenticado.")

            dispute = DisputeCase(
                dispute_id=f"DSP-{uuid.uuid4().hex[:8].upper()}",
                idempotency_key=idempotency_key,
                tx_id=tx_id,
                customer_id=customer_id,
                reason=reason,
                amount_brl=float(tx_row["amount_brl"]),
                provisional_credit_brl=provisional_credit_brl,
                status="OPENED",
                created_at=datetime.now(UTC),
            )
            conn.execute(
                """
                INSERT INTO disputes
                (dispute_id, idempotency_key, tx_id, customer_id, reason, amount_brl,
                 provisional_credit_brl, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dispute.dispute_id,
                    dispute.idempotency_key,
                    dispute.tx_id,
                    dispute.customer_id,
                    dispute.reason.value,
                    dispute.amount_brl,
                    dispute.provisional_credit_brl,
                    dispute.status,
                    dispute.created_at.isoformat(),
                ),
            )
            conn.execute(
                "UPDATE transactions SET status = ? WHERE tx_id = ? AND customer_id = ?",
                (TransactionStatus.DISPUTED.value, tx_id, customer_id),
            )
            self._log_audit(
                conn,
                customer_id,
                "DISPUTE_OPENED",
                {
                    "dispute_id": dispute.dispute_id,
                    "tx_id": tx_id,
                    "provisional_credit_brl": provisional_credit_brl,
                },
            )
            return dispute, True

    def apply_limit_increase_idempotent(
        self,
        customer_id: str,
        requested_limit_brl: float,
        approved_limit_brl: float,
        idempotency_key: str,
    ) -> tuple[LimitIncreaseRequest, bool]:
        """Idempotently apply an approved credit limit increase."""
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM limit_requests WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if existing:
                d = dict(existing)
                d["created_at"] = datetime.fromisoformat(d["created_at"])
                return LimitIncreaseRequest(**d), False

            card = self.get_card_by_customer(customer_id)
            if not card:
                raise ValueError("Cartão não encontrado para o cliente autenticado.")

            delta = max(0.0, approved_limit_brl - card.credit_limit_brl)
            req = LimitIncreaseRequest(
                request_id=f"LIM-{uuid.uuid4().hex[:8].upper()}",
                idempotency_key=idempotency_key,
                card_id=card.card_id,
                customer_id=customer_id,
                previous_limit_brl=card.credit_limit_brl,
                requested_limit_brl=requested_limit_brl,
                approved_limit_brl=approved_limit_brl,
                status="APPROVED",
                created_at=datetime.now(UTC),
            )
            conn.execute(
                """
                INSERT INTO limit_requests
                (request_id, idempotency_key, card_id, customer_id, previous_limit_brl,
                 requested_limit_brl, approved_limit_brl, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    req.request_id,
                    req.idempotency_key,
                    req.card_id,
                    req.customer_id,
                    req.previous_limit_brl,
                    req.requested_limit_brl,
                    req.approved_limit_brl,
                    req.status,
                    req.created_at.isoformat(),
                ),
            )
            conn.execute(
                """
                UPDATE cards
                SET credit_limit_brl = ?, available_limit_brl = available_limit_brl + ?
                WHERE card_id = ? AND customer_id = ?
                """,
                (approved_limit_brl, delta, card.card_id, customer_id),
            )
            self._log_audit(
                conn,
                customer_id,
                "LIMIT_INCREASE_APPROVED",
                {
                    "request_id": req.request_id,
                    "previous_limit_brl": req.previous_limit_brl,
                    "approved_limit_brl": approved_limit_brl,
                },
            )
            return req, True

    def record_hitl_approval(self, req: HITLApprovalRequest) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO hitl_approvals
                (approval_id, thread_id, customer_id, tool_name, risk_level, idempotency_key,
                 payload_json, summary_pt, status, reviewer_note, created_at, resolved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    req.approval_id,
                    req.thread_id,
                    req.customer_id,
                    req.tool_name,
                    req.risk_level.value,
                    req.idempotency_key,
                    json.dumps(req.payload, ensure_ascii=False),
                    req.summary_pt,
                    req.status,
                    req.reviewer_note,
                    req.created_at.isoformat(),
                    req.resolved_at.isoformat() if req.resolved_at else None,
                ),
            )

    def update_hitl_status(
        self,
        approval_id: str,
        status: str,
        reviewer_note: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE hitl_approvals
                SET status = ?, reviewer_note = ?, resolved_at = ?
                WHERE approval_id = ?
                """,
                (status, reviewer_note, datetime.now(UTC).isoformat(), approval_id),
            )

    def list_hitl_approvals(self, status: str | None = None) -> list[HITLApprovalRequest]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM hitl_approvals WHERE status = ? ORDER BY created_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM hitl_approvals ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
            items = []
            for r in rows:
                items.append(
                    HITLApprovalRequest(
                        approval_id=r["approval_id"],
                        thread_id=r["thread_id"],
                        customer_id=r["customer_id"],
                        tool_name=r["tool_name"],
                        risk_level=RiskLevel(r["risk_level"]),
                        idempotency_key=r["idempotency_key"],
                        payload=json.loads(r["payload_json"]),
                        summary_pt=r["summary_pt"],
                        status=r["status"],
                        reviewer_note=r["reviewer_note"],
                        created_at=datetime.fromisoformat(r["created_at"]),
                        resolved_at=(
                            datetime.fromisoformat(r["resolved_at"]) if r["resolved_at"] else None
                        ),
                    )
                )
            return items

    @staticmethod
    def _log_audit(
        conn: sqlite3.Connection,
        customer_id: str,
        action: str,
        details: dict[str, Any],
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_events (event_id, customer_id, action, details_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                f"AUD-{uuid.uuid4().hex[:8].upper()}",
                customer_id,
                action,
                json.dumps(details, ensure_ascii=False),
                datetime.now(UTC).isoformat(),
            ),
        )
