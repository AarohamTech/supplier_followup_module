"""Communication Hub query batching (supplier lists + PO lists).

1. The batched supplier-list builders must return exactly what the original
   one-supplier-at-a-time builders return, on messy random data (mixed name
   case/spaces, counter-only and non-PO messages, drafts, closed lines,
   suppliers without a master row), for admin, a scoped staff user and an
   employee.
2. The number of database queries must NOT grow with the number of suppliers
   or PO lines (the cause of the 20+ second loads).
3. The PO list keeps its exact counts on a hand-built supplier.

In-memory SQLite only — production data untouched."""
from __future__ import annotations

import os
import random
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_hub_batching.sqlite")

from sqlalchemy import create_engine, event, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import (  # noqa: E402,F401
    CommunicationMessage,
    CommunicationTask,
    MailHistory,
    ProcurementRecord,
    SupplierEmail,
    SupplierMaster,
    User,
)
from app.models.supplier_assignment import SupplierAssignment  # noqa: E402
from app.routers import communication_hub as hub  # noqa: E402
from app.routers import eportal_hub  # noqa: E402
from app.services.staff_scope import for_user  # noqa: E402

NOW = datetime(2026, 12, 10, 12, 0, 0)
MAIL_TYPES = ["PO_FOLLOWUP", "REMINDER", "ESCALATION", "DELAY_NOTICE", "GENERAL", "RED_ALERT"]


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    counter = {"n": 0}
    event.listen(engine, "before_cursor_execute",
                 lambda *a, **k: counter.__setitem__("n", counter["n"] + 1))
    try:
        yield db, counter
    finally:
        db.close()
        engine.dispose()


def _seed_random(db, n_suppliers: int, seed: int = 11) -> list[tuple]:
    """Messy realistic data. Returns [(supplier_id|None, display_name)]."""
    rnd = random.Random(seed)
    sups = [SupplierMaster(supplier_name=f"Test Supplier {i:03d}", is_active=True)
            for i in range(n_suppliers)]
    db.add_all(sups)
    db.commit()
    for i, s in enumerate(sups):
        if i % 5:
            db.add(SupplierEmail(supplier_id=s.id, supplier_name=s.supplier_name,
                                 to_emails=["x@test.example.com"], cc_emails=[], bcc_emails=[],
                                 escalation_emails=[], is_active=(i % 4 != 0)))
    names = [(s.id, s.supplier_name) for s in sups] + [(None, f"Loose Vendor {k}") for k in range(3)]
    for i, (sid, nm) in enumerate(names):
        for j in range(rnd.randint(2, 12)):
            db.add(ProcurementRecord(
                crm_no=f"C{i}-{j}", material_name=f"MAT {j}", supplier_po_no=f"{i:03d}-{j // 3:03d}",
                po_short_ref=(f"V{i}-{j // 4}" if rnd.random() < 0.8 else None),
                supplier_name=(nm if rnd.random() < 0.85 else "  " + nm.upper() + " "),
                signal=rnd.choice(["GREEN", "YELLOW", "RED", "BLACK", None]),
                po_status=rnd.choice(["APPROVED"] * 6 + ["CLOSED", None]),
                receipt_status=("COMPLETED" if rnd.random() < 0.1 else None),
                release_status=(None if rnd.random() < 0.95 else "PENDING"),
                shipment_date=NOW + timedelta(days=rnd.randint(-40, 40)),
                owner_emp_code=f"E{rnd.randint(1, 3)}",
            ))
    db.commit()
    sid_of = {nm.upper(): sid for sid, nm in names}
    for rec in db.scalars(select(ProcurementRecord)).all():
        clean = rec.supplier_name.strip()
        sid = sid_of.get(clean.upper())
        for k in range(rnd.randint(0, 4)):
            ts = NOW - timedelta(hours=rnd.randint(1, 900), seconds=rnd.randint(0, 59))
            mode = rnd.random()
            db.add(CommunicationMessage(
                direction=rnd.choice(["OUTGOING", "INCOMING", "INCOMING"]), channel="EMAIL", status="SENT",
                supplier_id=(sid if rnd.random() < 0.7 else None),
                supplier_name=(clean if mode < 0.8 else (None if sid and rnd.random() < 0.5 else clean.lower())),
                procurement_record_id=(rec.id if mode < 0.6 else None),
                supplier_po_no=(rec.supplier_po_no if mode < 0.9 else None),
                subject=f"Re {rec.supplier_po_no} {k}", body="hello", created_at=ts,
                read_at=(ts if rnd.random() < 0.5 else None),
            ))
        for k in range(rnd.randint(0, 2)):
            ts = NOW - timedelta(hours=rnd.randint(1, 900), seconds=rnd.randint(0, 59))
            db.add(MailHistory(
                procurement_record_id=rec.id, supplier_id=sid, supplier_name=clean,
                supplier_po_no=rec.supplier_po_no, material_name=rec.material_name,
                to_emails=["a@b.com"], cc_emails=[], bcc_emails=[], escalation_emails=[],
                subject=f"Mail {rec.supplier_po_no} {k}", body="x", mail_type=rnd.choice(MAIL_TYPES),
                sent_status=rnd.choice(["SENT", "DRAFT", "FAILED"]), created_at=ts,
            ))
        if rnd.random() < 0.25:
            db.add(CommunicationTask(
                title=f"T {rec.supplier_po_no}", supplier_id=sid, supplier_name=clean,
                supplier_po_no=rec.supplier_po_no, procurement_record_id=rec.id,
                status=rnd.choice(["TODO", "DONE", "IN_PROGRESS"]), priority="MEDIUM",
            ))
    db.commit()
    return names


def _staff_user(db) -> User:
    u = User(email="staff@test.example.com", hashed_password="x", role="user", emp_code="E1")
    db.add(u)
    db.commit()
    first = db.scalar(select(SupplierMaster).order_by(SupplierMaster.id))
    db.add(SupplierAssignment(supplier_id=first.id, user_id=u.id))  # one assigned supplier
    db.commit()
    return u


class SupplierListMatchesOriginalTests(unittest.TestCase):
    """Batched builder == original builder, row by row, field by field."""

    def test_admin_supplier_list_matches_original(self):
        with _temp_db() as (db, _q):
            names = _seed_random(db, 25)
            batched = hub._build_supplier_entries(db, names, None)
            original = [hub._build_supplier_entry(db, sid, nm, None) for sid, nm in names]
            self.assertEqual(len(batched), len(names))
            for b, o in zip(batched, original):
                self.assertEqual(b, o, f"mismatch for {o['supplier_name']}")

    def test_staff_user_supplier_list_matches_original(self):
        with _temp_db() as (db, _q):
            names = _seed_random(db, 25, seed=23)
            scope = for_user(db, _staff_user(db))
            self.assertIsNotNone(scope)
            batched = hub._build_supplier_entries(db, names, scope)
            original = [hub._build_supplier_entry(db, sid, nm, scope) for sid, nm in names]
            for b, o in zip(batched, original):
                self.assertEqual(b, o, f"mismatch for {o['supplier_name']}")

    def test_employee_supplier_list_matches_original(self):
        with _temp_db() as (db, _q):
            names = _seed_random(db, 25, seed=37)
            for emp in ("E1", "E2", "E3"):
                batched = eportal_hub._build_scoped_supplier_entries(db, emp, names)
                original = [eportal_hub._build_scoped_supplier_entry(db, emp, sid, nm)
                            for sid, nm in names]
                for b, o in zip(batched, original):
                    self.assertEqual(b, o, f"{emp}: mismatch for {o['supplier_name']}")

    def test_empty_input_returns_empty_list(self):
        with _temp_db() as (db, _q):
            self.assertEqual(hub._build_supplier_entries(db, [], None), [])
            self.assertEqual(eportal_hub._build_scoped_supplier_entries(db, "E1", []), [])

    def test_full_endpoint_still_returns_all_live_suppliers(self):
        with _temp_db() as (db, _q):
            _seed_random(db, 15, seed=5)
            rows = hub.list_suppliers(db=db)
            self.assertTrue(rows)
            for r in rows:
                for key in ("supplier_id", "supplier_name", "open_po_count", "mail_count",
                            "draft_mail_count", "task_count", "unread_inbound", "non_po_count",
                            "highest_signal", "health_score", "mapping_status",
                            "last_subject", "last_activity_at"):
                    self.assertIn(key, r)


class QueryCountDoesNotGrowTests(unittest.TestCase):
    """The slowness came from ~7 queries per supplier and ~8 per PO thread."""

    def _supplier_list_queries(self, n_suppliers: int) -> int:
        with _temp_db() as (db, q):
            _seed_random(db, n_suppliers, seed=3)
            q["n"] = 0
            hub.list_suppliers(db=db)
            return q["n"]

    def test_staff_supplier_list_query_count_is_flat(self):
        small, big = self._supplier_list_queries(5), self._supplier_list_queries(40)
        self.assertEqual(small, big, f"5 suppliers: {small} queries, 40 suppliers: {big}")
        self.assertLess(big, 25)

    def test_employee_supplier_list_query_count_is_flat(self):
        counts = []
        for n in (5, 40):
            with _temp_db() as (db, q):
                _seed_random(db, n, seed=3)
                emp = User(email="e@employee.example.com", hashed_password="x",
                           role="employee", emp_code="E1", username="emp1")
                db.add(emp)
                db.commit()
                q["n"] = 0
                rows = eportal_hub.list_suppliers(user=emp, db=db)
                self.assertTrue(rows)
                counts.append(q["n"])
        self.assertEqual(counts[0], counts[1], f"queries: {counts}")
        self.assertLess(counts[1], 25)

    def test_po_list_query_count_is_flat(self):
        counts = []
        for n_lines in (6, 90):
            with _temp_db() as (db, q):
                s = SupplierMaster(supplier_name="BIG SUPPLIER", is_active=True)
                db.add(s)
                db.commit()
                for j in range(n_lines):
                    db.add(ProcurementRecord(crm_no=f"C{j}", material_name=f"M{j}",
                                             supplier_po_no=f"PO-{j // 3}", po_short_ref=f"V-{j // 3}",
                                             supplier_name="BIG SUPPLIER", signal="YELLOW"))
                db.commit()
                q["n"] = 0
                rows = hub.supplier_pos_by_id(supplier_id=s.id, db=db)
                self.assertEqual(len(rows), n_lines // 3)
                counts.append(q["n"])
        self.assertEqual(counts[0], counts[1], f"queries: {counts}")
        self.assertLess(counts[1], 20)


class PoListCountsTests(unittest.TestCase):
    """Exact per-thread numbers on a hand-built supplier."""

    def test_po_thread_counts_and_closed_thread_rules(self):
        with _temp_db() as (db, _q):
            s = SupplierMaster(supplier_name="ACME TOOLS", is_active=True)
            db.add(s)
            db.commit()

            def line(crm, po, ref, **kw):
                r = ProcurementRecord(crm_no=crm, material_name=crm, supplier_po_no=po,
                                      po_short_ref=ref, supplier_name="ACME TOOLS", **kw)
                db.add(r)
                db.commit()
                return r

            a1 = line("A1", "PO-A", "VPO-A", signal="RED")
            a2 = line("A2", "PO-A", "VPO-A", signal="GREEN")
            b1 = line("B1", "PO-B", "VPO-B", signal="GREEN")
            c1 = line("C1", "PO-C", "VPO-C", po_status="CLOSED")  # closed, has unread
            d1 = line("D1", "PO-D", "VPO-D", po_status="CLOSED")  # closed, read but recent
            e1 = line("E1", "PO-E", "VPO-E", po_status="CLOSED")  # closed, read and old

            def msg(**kw):
                base = dict(direction="INCOMING", channel="EMAIL", status="RECEIVED",
                            subject="s", body="b", supplier_name="ACME TOOLS")
                base.update(kw)
                db.add(CommunicationMessage(**base))

            t1, t2 = NOW - timedelta(hours=5), NOW - timedelta(hours=1)
            msg(procurement_record_id=a1.id, supplier_po_no="PO-A", created_at=t1)            # unread
            msg(procurement_record_id=a2.id, supplier_po_no="PO-A", created_at=t1, read_at=t1)  # read
            msg(supplier_po_no="PO-A", created_at=t2)                         # counter-only, unread
            msg(supplier_po_no="PO-A", supplier_name="OTHER CO", created_at=t2)  # other supplier
            msg(procurement_record_id=b1.id, supplier_po_no="PO-A", created_at=t2)  # linked to B
            msg(direction="OUTGOING", procurement_record_id=a1.id, supplier_po_no="PO-A")  # not inbound
            msg(procurement_record_id=c1.id, supplier_po_no="PO-C", created_at=t1)  # unread on closed
            msg(procurement_record_id=d1.id, supplier_po_no="PO-D", created_at=t1, read_at=t1)
            old = NOW - timedelta(days=hub.CLOSED_THREAD_RECENT_DAYS + 5)
            msg(procurement_record_id=e1.id, supplier_po_no="PO-E", created_at=old, read_at=old)
            for rid, at in ((a1.id, t1), (a2.id, t2), (b1.id, t1)):
                db.add(MailHistory(procurement_record_id=rid, supplier_name="ACME TOOLS",
                                   supplier_po_no="PO-A", material_name="m", to_emails=[],
                                   cc_emails=[], bcc_emails=[], escalation_emails=[], subject="m",
                                   body="m", mail_type="PO_FOLLOWUP", created_at=at))
            db.add(CommunicationTask(title="t1", supplier_name="ACME TOOLS", supplier_po_no="PO-A",
                                     procurement_record_id=a1.id, status="TODO", priority="MEDIUM"))
            db.add(CommunicationTask(title="t2", supplier_name="ACME TOOLS", supplier_po_no="PO-A",
                                     procurement_record_id=a2.id, status="DONE", priority="MEDIUM"))
            db.commit()

            rows = {r["po_ref"]: r for r in hub.supplier_pos_by_id(supplier_id=s.id, db=db)}
            # Reading a reply never hides its thread: VPO-D (read, recent) stays;
            # only VPO-E (read, supplier silent for 30+ days) is hidden.
            self.assertEqual(set(rows), {"VPO-A", "VPO-B", "VPO-C", "VPO-D"})

            a = rows["VPO-A"]
            self.assertEqual(a["unread_inbound"], 2)  # a1 unread + counter-only
            self.assertEqual(a["mail_count"], 2)
            self.assertEqual(a["task_count"], 1)      # DONE task not counted
            self.assertEqual(a["latest_inbound_at"], t2.isoformat())
            self.assertEqual(a["last_activity_at"], t2.isoformat())
            self.assertFalse(a["closed"])

            b = rows["VPO-B"]
            self.assertEqual(b["unread_inbound"], 1)  # linked to b1 → belongs to B
            self.assertEqual(b["mail_count"], 1)
            self.assertEqual(b["task_count"], 0)

            c = rows["VPO-C"]
            self.assertTrue(c["closed"])              # closed but unread → still shown
            self.assertEqual(c["unread_inbound"], 1)

            # Unread threads first, then by signal (RED before GREEN).
            order = [r["po_ref"] for r in hub.supplier_pos_by_id(supplier_id=s.id, db=db)]
            self.assertEqual(order[0], "VPO-A")

    def test_supplier_with_no_pos_returns_empty_list(self):
        with _temp_db() as (db, _q):
            s = SupplierMaster(supplier_name="EMPTY CO", is_active=True)
            db.add(s)
            db.commit()
            self.assertEqual(hub.supplier_pos_by_id(supplier_id=s.id, db=db), [])
            self.assertEqual(hub.pos_by_supplier_name(supplier_name="NOBODY", db=db), [])


if __name__ == "__main__":
    unittest.main()
