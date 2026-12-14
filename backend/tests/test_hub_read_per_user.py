"""Communication Hub Gmail-style read state: per user, mark read / unread.

DB-backed with in-memory SQLite (production data untouched)."""
from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from datetime import datetime

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_hub_read_per_user.sqlite")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import (  # noqa: E402,F401
    CommunicationMessage,
    CommunicationMessageRead,
    ProcurementRecord,
    SupplierMaster,
    User,
)
from app.routers import communication_hub as hub  # noqa: E402


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _user(db, name, role="admin"):
    u = User(email=f"{name.lower()}@example.com", username=name.lower(), full_name=name,
             hashed_password="x", role=role, is_active=True)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _supplier(db, name="ACME TOOLS", po="ACME-1"):
    s = SupplierMaster(supplier_name=name, is_active=True)
    db.add(s)
    rec = ProcurementRecord(crm_no=f"C-{name}", material_name="Bolt",
                            supplier_po_no=po, supplier_name=name)
    db.add(rec)
    db.commit()
    db.refresh(s)
    db.refresh(rec)
    return s, rec


def _incoming(db, *, name="ACME TOOLS", po="ACME-1", read=False, subject="reply"):
    m = CommunicationMessage(
        direction="INCOMING", status="RECEIVED", channel="EMAIL",
        supplier_name=name, supplier_po_no=po, subject=subject, body="hi",
        read_at=datetime.utcnow() if read else None,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def _unread(db, viewer, name="ACME TOOLS"):
    rows = {r["supplier_name"]: r for r in hub.list_suppliers(db=db, viewer=viewer)}
    return rows[name]["unread_inbound"] if name in rows else 0


def _po_unread(db, viewer, supplier):
    pos = hub.supplier_pos_by_id(supplier_id=supplier.id, db=db, viewer=viewer)
    return pos[0]["unread_inbound"]


class PerUserReadTests(unittest.TestCase):
    def test_opening_marks_read_only_for_that_user(self):
        with _temp_db() as db:
            vijay, admin = _user(db, "Vijay", "user"), _user(db, "Admin")
            sup, _rec = _supplier(db)
            _incoming(db)
            self.assertEqual(_unread(db, vijay), 1)
            self.assertEqual(_unread(db, admin), 1)

            hub.mark_thread_read(supplier_po_no="ACME-1", db=db, viewer=vijay)

            self.assertEqual(_unread(db, vijay), 0)
            self.assertEqual(_po_unread(db, vijay, sup), 0)
            # Admin still sees it as new until Admin opens it.
            self.assertEqual(_unread(db, admin), 1)
            self.assertEqual(_po_unread(db, admin, sup), 1)
            # Dashboard count is per user too.
            self.assertEqual(hub.comm_dashboard(db=db, viewer=vijay)["unread_inbound"], 0)
            self.assertEqual(hub.comm_dashboard(db=db, viewer=admin)["unread_inbound"], 1)

            hub.mark_thread_read(supplier_po_no="ACME-1", db=db, viewer=admin)
            self.assertEqual(_unread(db, admin), 0)

    def test_mark_unread_brings_badge_back_for_that_user_only(self):
        with _temp_db() as db:
            vijay, admin = _user(db, "Vijay", "user"), _user(db, "Admin")
            sup, rec = _supplier(db)
            _incoming(db)
            _incoming(db)
            for u in (vijay, admin):
                hub.mark_thread_read(supplier_po_no="ACME-1", db=db, viewer=u)
            self.assertEqual(_unread(db, vijay), 0)

            out = hub.mark_thread_unread(
                supplier_po_no="ACME-1", procurement_record_id=rec.id, db=db, viewer=vijay)
            self.assertEqual(out["marked"], 1)
            # Gmail-style: the conversation is unread again (its latest mail).
            self.assertEqual(_unread(db, vijay), 1)
            self.assertEqual(_po_unread(db, vijay, sup), 1)
            self.assertEqual(_unread(db, admin), 0)

            # Toggle back.
            hub.mark_thread_read(supplier_po_no="ACME-1", db=db, viewer=vijay)
            self.assertEqual(_unread(db, vijay), 0)

    def test_state_saved_in_database(self):
        with _temp_db() as db:
            vijay = _user(db, "Vijay", "user")
            _supplier(db)
            m = _incoming(db)
            hub.mark_thread_read(supplier_po_no="ACME-1", db=db, viewer=vijay)
            row = db.query(CommunicationMessageRead).filter_by(message_id=m.id, user_id=vijay.id).one()
            self.assertTrue(row.is_read)
            db.refresh(m)
            # Shared "someone opened it" stamp is kept for reports.
            self.assertIsNotNone(m.read_at)
            self.assertTrue(m.read_tracked)
            hub.mark_thread_unread(supplier_po_no="ACME-1", db=db, viewer=vijay)
            db.refresh(row)
            self.assertFalse(row.is_read)

    def test_old_read_mail_stays_read_for_everyone(self):
        with _temp_db() as db:
            vijay, admin = _user(db, "Vijay", "user"), _user(db, "Admin")
            _supplier(db)
            _incoming(db, read=True)  # read before per-user tracking
            self.assertEqual(_unread(db, vijay), 0)
            self.assertEqual(_unread(db, admin), 0)
            # Vijay marks it unread: only Vijay's badge comes back.
            hub.mark_thread_unread(supplier_po_no="ACME-1", db=db, viewer=vijay)
            self.assertEqual(_unread(db, vijay), 1)
            self.assertEqual(_unread(db, admin), 0)

    def test_new_mail_after_reading_is_unread_again(self):
        with _temp_db() as db:
            vijay = _user(db, "Vijay", "user")
            _supplier(db)
            _incoming(db)
            hub.mark_thread_read(supplier_po_no="ACME-1", db=db, viewer=vijay)
            _incoming(db)  # supplier writes again
            self.assertEqual(_unread(db, vijay), 1)

    def test_no_po_mails_per_user(self):
        with _temp_db() as db:
            vijay, admin = _user(db, "Vijay", "user"), _user(db, "Admin")
            sup, _rec = _supplier(db)
            _incoming(db, po=None, subject="Price list")

            def other(u):
                return hub.list_other_mails(supplier_id=sup.id, supplier_name=sup.supplier_name,
                                            db=db, viewer=u)[0]["unread_inbound"]

            self.assertEqual(other(vijay), 1)
            hub.mark_thread_read(supplier_id=sup.id, supplier_name=sup.supplier_name,
                                 non_po_subject="Price list", db=db, viewer=vijay)
            self.assertEqual(other(vijay), 0)
            self.assertEqual(other(admin), 1)
            hub.mark_thread_unread(supplier_id=sup.id, supplier_name=sup.supplier_name,
                                   non_po_subject="Price list", db=db, viewer=vijay)
            self.assertEqual(other(vijay), 1)

    def test_mark_unread_needs_a_mail(self):
        with _temp_db() as db:
            vijay = _user(db, "Vijay", "user")
            _supplier(db)
            with self.assertRaises(HTTPException) as ctx:
                hub.mark_thread_unread(supplier_po_no="ACME-1", db=db, viewer=vijay)
            self.assertEqual(ctx.exception.status_code, 404)

    def test_each_mail_shows_and_toggles_its_own_state(self):
        with _temp_db() as db:
            vijay, admin = _user(db, "Vijay", "user"), _user(db, "Admin")
            sup, rec = _supplier(db)
            m1, m2 = _incoming(db, subject="dispatch"), _incoming(db, subject="invoice")

            def flags(u):
                th = hub.get_thread(procurement_record_id=rec.id, db=db, viewer=u)
                return {m["subject"]: m["unread"] for m in th["messages"] if m["direction"] == "INCOMING"}

            self.assertEqual(flags(vijay), {"dispatch": True, "invoice": True})
            hub.mark_thread_read(supplier_po_no="ACME-1", db=db, viewer=vijay)
            self.assertEqual(flags(vijay), {"dispatch": False, "invoice": False})

            # One mail only, one user only.
            out = hub.set_message_read_state(message_id=m1.id, read=False, db=db, viewer=vijay)
            self.assertTrue(out["unread"])
            self.assertEqual(flags(vijay), {"dispatch": True, "invoice": False})
            self.assertEqual(_po_unread(db, vijay, sup), 1)
            self.assertEqual(flags(admin), {"dispatch": True, "invoice": True})

            hub.set_message_read_state(message_id=m2.id, read=False, db=db, viewer=vijay)
            self.assertEqual(_po_unread(db, vijay, sup), 2)
            hub.set_message_read_state(message_id=m1.id, read=True, db=db, viewer=vijay)
            self.assertEqual(flags(vijay), {"dispatch": False, "invoice": True})

    def test_single_mail_toggle_rejects_unknown_or_outgoing(self):
        with _temp_db() as db:
            vijay = _user(db, "Vijay", "user")
            _supplier(db)
            out_msg = CommunicationMessage(direction="OUTGOING", status="SENT", channel="EMAIL",
                                           supplier_name="ACME TOOLS", supplier_po_no="ACME-1",
                                           subject="our mail", body="x")
            db.add(out_msg)
            db.commit()
            for mid in (out_msg.id, 99999):
                with self.assertRaises(HTTPException) as ctx:
                    hub.set_message_read_state(message_id=mid, read=False, db=db, viewer=vijay)
                self.assertEqual(ctx.exception.status_code, 404)

    def test_important_and_pin_are_per_user(self):
        with _temp_db() as db:
            vijay, admin = _user(db, "Vijay", "user"), _user(db, "Admin")
            sup, rec = _supplier(db)
            m1, m2 = _incoming(db, subject="dispatch"), _incoming(db, subject="invoice")

            def flags(u):
                th = hub.get_thread(procurement_record_id=rec.id, db=db, viewer=u)
                return {m["subject"]: (m["important"], m["pinned"]) for m in th["messages"]}

            self.assertEqual(flags(vijay), {"dispatch": (False, False), "invoice": (False, False)})
            out = hub.set_message_flags(message_id=m1.id, important=True, db=db, viewer=vijay)
            self.assertEqual((out["important"], out["pinned"]), (True, False))
            hub.set_message_flags(message_id=m2.id, pinned=True, db=db, viewer=vijay)
            self.assertEqual(flags(vijay), {"dispatch": (True, False), "invoice": (False, True)})
            # Nothing changes for the admin.
            self.assertEqual(flags(admin), {"dispatch": (False, False), "invoice": (False, False)})

            # Important filter source: only Vijay's starred mail counts.
            self.assertEqual(
                hub.important_suppliers(db=db, viewer=vijay),
                [{"supplier_name": "ACME TOOLS", "important": 1}],
            )
            self.assertEqual(hub.important_suppliers(db=db, viewer=admin), [])

            # Un-star keeps the pin; starring does not touch read state.
            hub.set_message_flags(message_id=m1.id, important=False, db=db, viewer=vijay)
            hub.set_message_flags(message_id=m2.id, important=True, db=db, viewer=vijay)
            self.assertEqual(flags(vijay), {"dispatch": (False, False), "invoice": (True, True)})
            self.assertEqual(_po_unread(db, vijay, sup), 2)

    def test_flags_need_a_change_and_a_known_mail(self):
        with _temp_db() as db:
            vijay = _user(db, "Vijay", "user")
            _supplier(db)
            m1 = _incoming(db)
            with self.assertRaises(HTTPException) as ctx:
                hub.set_message_flags(message_id=m1.id, db=db, viewer=vijay)
            self.assertEqual(ctx.exception.status_code, 400)
            with self.assertRaises(HTTPException) as ctx:
                hub.set_message_flags(message_id=99999, pinned=True, db=db, viewer=vijay)
            self.assertEqual(ctx.exception.status_code, 404)

    def test_reading_never_reorders_lists(self):
        """WhatsApp-style: read state changes a row's look, never its place."""
        with _temp_db() as db:
            vijay = _user(db, "Vijay", "user")
            sup, _rec = _supplier(db, po="ACME-1")
            db.add(ProcurementRecord(crm_no="C-2", material_name="Nut", supplier_po_no="ACME-2",
                                     supplier_name="ACME TOOLS"))
            _beta, _ = _supplier(db, name="BETA STEEL", po="BETA-1")
            db.commit()
            _incoming(db, po="ACME-2")                       # unread on the 2nd PO
            _incoming(db, name="BETA STEEL", po="BETA-1")    # unread for BETA
            _incoming(db, po=None, subject="price list")     # no-PO threads
            _incoming(db, po=None, subject="holiday notice")

            def po_order():
                return [p["supplier_po_no"] for p in hub.supplier_pos_by_id(supplier_id=sup.id, db=db, viewer=vijay)]

            def other_order():
                return [o["thread_key"] for o in hub.list_other_mails(
                    supplier_id=sup.id, supplier_name="ACME TOOLS", db=db, viewer=vijay)]

            def supplier_order():
                return [s["supplier_name"] for s in hub.list_suppliers(db=db, viewer=vijay)]

            before = (po_order(), other_order(), supplier_order())
            hub.mark_thread_read(supplier_po_no="ACME-2", db=db, viewer=vijay)
            hub.mark_thread_read(supplier_po_no="BETA-1", db=db, viewer=vijay)
            hub.mark_thread_read(supplier_id=sup.id, supplier_name="ACME TOOLS",
                                 non_po_subject="price list", db=db, viewer=vijay)
            after_read = (po_order(), other_order(), supplier_order())
            self.assertEqual(before, after_read)

            hub.mark_thread_unread(supplier_po_no="ACME-2", db=db, viewer=vijay)
            self.assertEqual(before, (po_order(), other_order(), supplier_order()))

    def test_without_user_keeps_old_shared_behaviour(self):
        with _temp_db() as db:
            _supplier(db)
            _incoming(db)
            hub.mark_thread_read(supplier_po_no="ACME-1", db=db)
            rows = {r["supplier_name"]: r for r in hub.list_suppliers(db=db)}
            self.assertEqual(rows["ACME TOOLS"]["unread_inbound"], 0)


if __name__ == "__main__":
    unittest.main()
