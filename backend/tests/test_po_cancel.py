"""PO cancel requests: multi-PO request, validation, ERP decision webhook, eportal scoping."""
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Notification, PoCancelRequest, ProcurementRecord, User
from app.routers import employee_portal as ep
from app.routers import webhooks as wh
from app.services import po_cancel_service as pcs


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    # No ERP in tests: the outbound call reports "not configured".
    with patch("app.services.crm_config.get_current_crm_config", return_value=None):
        try:
            yield db
        finally:
            db.close()
            engine.dispose()


def _po(db, *, crm, po="PO9", supplier="Acme", owner="E1", po_status="APPROVED", keys=True):
    # keys: the ERP line keys every cancellable line needs (po_line_keys.py).
    codes = dict(ref_trn_no=f"119{abs(hash(crm)) % 10**9}", cust_material_code=1010000001,
                 po_trn_no=f"102{abs(hash(crm)) % 10**9}", po_material_code=1010000002) if keys else {}
    r = ProcurementRecord(
        crm_no=crm, material_name=f"M-{crm}", supplier_po_no=po, supplier_name=supplier,
        owner_emp_code=owner, po_status=po_status, **codes,
    )
    db.add(r)
    db.commit()
    return r


def _status(db):
    return {r.crm_no: r.cancellation_status for r in db.query(ProcurementRecord).all()}


class CreateRequestTests(unittest.TestCase):
    def test_lines_from_several_pos_go_in_one_request(self):
        with _temp_db() as db:
            a1 = _po(db, crm="A1", po="PO1", supplier="Acme")
            a2 = _po(db, crm="A2", po="PO1", supplier="Acme")
            b1 = _po(db, crm="B1", po="PO2", supplier="Beta")
            res = pcs.create_cancel_request(
                db, line_ids=[a1.id, a2.id, b1.id], created_by="E1", created_by_name="Ninad",
                remark="  customer cancelled  ",
            )
            self.assertTrue(res["request_id"].startswith("HC-CXL-"))
            self.assertEqual(res["records_updated"], 3)
            self.assertEqual(res["pos"], 2)
            self.assertFalse(res["external"]["raised"])  # ERP not configured in tests
            self.assertEqual(_status(db), {"A1": "PENDING", "A2": "PENDING", "B1": "PENDING"})
            rec = db.get(ProcurementRecord, a1.id)
            self.assertEqual(rec.cancel_remark, "customer cancelled")
            self.assertEqual(rec.cancel_request_id, res["request_id"])
            req = db.query(PoCancelRequest).one()
            self.assertEqual(req.line_ids, [a1.id, a2.id, b1.id])
            self.assertEqual(req.send_status, "FAILED")

    def test_not_generated_po_line_is_sent_as_indent(self):
        # PO not generated yet: no PO keys, placeholder TrnNo "0". Still cancellable.
        with _temp_db() as db:
            ng = ProcurementRecord(
                crm_no="NG1", material_name="INSERT TQC", supplier_po_no="007031",
                owner_emp_code="E1", po_status="NOT GENERATED", ref_trn_no="1190007031",
                cust_material_code=1010000009, crm_raw={"TrnNo": 0},
            )
            db.add(ng)
            db.commit()
            self.assertIsNone(pcs.why_not_cancellable(ng))
            res = pcs.create_cancel_request(db, line_ids=[ng.id], created_by="E1", remark="not required")
            self.assertEqual(_status(db), {"NG1": "PENDING"})
            (ln,) = pcs.preview_erp_payload(db, res["request_id"])["Lines"]
            self.assertEqual(ln["CancelLevel"], "INDENT")
            self.assertEqual((ln["RefTrnNo"], ln["CustMaterialCode"]), ("1190007031", 1010000009))
            self.assertIsNone(ln["PoRefTrnNo"])
            self.assertIsNone(ln["PoMaterialCode"])

    def test_erp_payload_preview_sends_nothing(self):
        with _temp_db() as db:
            a1 = _po(db, crm="A1", po="PO1")
            b1 = _po(db, crm="B1", po="PO2")
            res = pcs.create_cancel_request(
                db, line_ids=[a1.id, b1.id], created_by="E1", remark="rate issue",
            )
            req = db.query(PoCancelRequest).one()
            attempts = req.send_attempts
            body = pcs.preview_erp_payload(db, res["request_id"])
            self.assertEqual({ln["RequestId"] for ln in body["Lines"]}, {res["request_id"]})
            self.assertEqual({ln["Remark"] for ln in body["Lines"]}, {"rate issue"})
            lines = body["Lines"]
            self.assertEqual(sorted(ln["LineId"] for ln in lines), sorted([a1.id, b1.id]))
            for ln in lines:
                for key in pcs.LINE_KEY_FIELDS:
                    self.assertIn(key, ln)
            self.assertEqual(db.get(PoCancelRequest, req.id).send_attempts, attempts)
            with self.assertRaises(pcs.CancelRequestError) as ctx:
                pcs.preview_erp_payload(db, "HC-CXL-NOPE")
            self.assertEqual(ctx.exception.status, 404)

    def test_erp_lines_lists_every_request_line_flat(self):
        with _temp_db() as db:
            a1 = _po(db, crm="A1", po="PO1")
            a2 = _po(db, crm="A2", po="PO1")
            b1 = _po(db, crm="B1", po="PO2")
            r1 = pcs.create_cancel_request(db, line_ids=[a1.id, a2.id], created_by="E1", remark="r1")
            r2 = pcs.create_cancel_request(db, line_ids=[b1.id], created_by="E1", remark="r2")
            pcs.apply_erp_decision(db, request_id=r2["request_id"], lines=[
                {"LineId": b1.id, "Status": "REJECTED", "Remark": "no"}])

            pending = pcs.erp_lines(db)
            self.assertEqual(pending["total"], 2)
            self.assertEqual({ln["RequestId"] for ln in pending["lines"]}, {r1["request_id"]})
            ln = pending["lines"][0]
            for key in ("RequestId", "PoNo", "LineId", "Remark", "Status", *pcs.LINE_KEY_FIELDS):
                self.assertIn(key, ln)
            self.assertNotIn("CrmFields", ln)
            self.assertNotIn("Pos", ln)

            everything = pcs.erp_lines(db, status=None, include_crm_fields=True)
            self.assertEqual(everything["total"], 3)
            rejected = [x for x in everything["lines"] if x["LineId"] == b1.id][0]
            self.assertEqual((rejected["Status"], rejected["DecisionRemark"]), ("REJECTED", "no"))
            self.assertIn("CrmFields", rejected)
            self.assertEqual(pcs.erp_lines(db, status="REJECTED")["total"], 1)

    def test_per_line_remark_overrides_the_request_remark(self):
        with _temp_db() as db:
            a = _po(db, crm="A1")
            b = _po(db, crm="B1")
            pcs.create_cancel_request(
                db, line_ids=[a.id, b.id], created_by="E1", remark="general",
                line_remarks={b.id: "wrong size"},
            )
            self.assertEqual(db.get(ProcurementRecord, a.id).cancel_remark, "general")
            self.assertEqual(db.get(ProcurementRecord, b.id).cancel_remark, "wrong size")

    def test_blocked_lines_reject_the_whole_request(self):
        with _temp_db() as db:
            ok = _po(db, crm="OK")
            no_codes = _po(db, crm="NC", keys=False)
            with self.assertRaises(pcs.CancelRequestError) as ctx:
                pcs.create_cancel_request(db, line_ids=[ok.id, no_codes.id], created_by="E1", remark="x")
            self.assertEqual(ctx.exception.status, 409)
            self.assertIn("missing RefTrnNo, CustMaterialCode, PoRefTrnNo, PoMaterialCode",
                          ctx.exception.lines[0]["reason"])
            self.assertEqual(_status(db), {"OK": None, "NC": None})  # nothing marked

    def test_pending_line_cannot_be_requested_twice(self):
        with _temp_db() as db:
            a = _po(db, crm="A1")
            pcs.create_cancel_request(db, line_ids=[a.id], created_by="E1", remark="x")
            with self.assertRaises(pcs.CancelRequestError) as ctx:
                pcs.create_cancel_request(db, line_ids=[a.id], created_by="E1", remark="x")
            self.assertEqual(ctx.exception.status, 409)

    def test_owner_scope_hides_other_employees_lines(self):
        with _temp_db() as db:
            mine = _po(db, crm="M", owner="E1")
            theirs = _po(db, crm="T", owner="E2")
            with self.assertRaises(pcs.CancelRequestError) as ctx:
                pcs.create_cancel_request(
                    db, line_ids=[mine.id, theirs.id], created_by="E1", remark="x", owner_emp_code="E1",
                )
            self.assertEqual(ctx.exception.status, 404)
            self.assertEqual(ctx.exception.lines, [{"LineId": theirs.id, "reason": "not found"}])

    def test_whole_po_shortcut_takes_only_cancellable_lines(self):
        with _temp_db() as db:
            _po(db, crm="C1", owner="E1")
            _po(db, crm="C2", owner="E1")
            _po(db, crm="C3", owner="E2")
            res = pcs.request_cancellation(
                db, supplier_po_no="PO9", supplier_name="Acme", requested_by="E1", owner_emp_code="E1",
            )
            self.assertEqual(res["records_updated"], 2)
            self.assertEqual(_status(db), {"C1": "PENDING", "C2": "PENDING", "C3": None})
            self.assertIsNone(pcs.request_cancellation(
                db, supplier_po_no="NOPE", supplier_name="Acme", requested_by="E1", owner_emp_code="E1",
            ))


class DecisionTests(unittest.TestCase):
    def _request(self, db, user_id=None):
        a = _po(db, crm="A1", po="PO1")
        b = _po(db, crm="B1", po="PO2", supplier="Beta")
        res = pcs.create_cancel_request(
            db, line_ids=[a.id, b.id], created_by="E1", remark="x", created_by_user_id=user_id,
        )
        return res["request_id"], a, b

    def test_approved_cancels_and_rejected_keeps_the_reason(self):
        with _temp_db() as db:
            rid, a, b = self._request(db)
            out = pcs.apply_erp_decision(
                db, request_id=rid, erp_request_no="PCR/1", action_by="PURCHASE HEAD",
                action_at=datetime(2026, 12, 14, 11, 30, tzinfo=timezone.utc),
                lines=[
                    {"LineId": a.id, "Status": "APPROVED", "Remark": ""},
                    {"LineId": b.id, "Status": "REJECTED", "Remark": "GRN already posted"},
                ],
            )
            self.assertEqual(out["applied"], 2)
            self.assertEqual(_status(db), {"A1": "CANCELLED", "B1": "REJECTED"})
            rb = db.get(ProcurementRecord, b.id)
            self.assertEqual(rb.cancel_decision_remark, "GRN already posted")
            self.assertEqual(rb.cancel_decided_by, "PURCHASE HEAD")
            self.assertEqual(rb.cancel_decided_at, datetime(2026, 12, 14, 11, 30))
            req = db.query(PoCancelRequest).one()
            self.assertEqual(req.status, "CLOSED")
            self.assertEqual(req.erp_request_no, "PCR/1")

    def test_partial_decision_keeps_request_open_and_repeat_changes_nothing(self):
        with _temp_db() as db:
            rid, a, b = self._request(db)
            lines = [{"LineId": a.id, "Status": "APPROVED"}]
            pcs.apply_erp_decision(db, request_id=rid, lines=lines)
            self.assertEqual(db.query(PoCancelRequest).one().status, "OPEN")
            again = pcs.apply_erp_decision(db, request_id=rid, lines=lines)
            self.assertEqual(again["applied"], 0)
            self.assertEqual(again["Lines"][0]["reason"], "already decided")

    def test_unknown_line_is_reported_not_applied(self):
        with _temp_db() as db:
            rid, a, _ = self._request(db)
            out = pcs.apply_erp_decision(db, request_id=rid, lines=[{"LineId": 9999, "Status": "APPROVED"}])
            self.assertEqual(out["Lines"][0], {"LineId": 9999, "applied": False, "Status": "APPROVED", "reason": "unknown LineId"})

    def test_rejection_without_remark_and_bad_status_are_422(self):
        with _temp_db() as db:
            rid, a, _ = self._request(db)
            for line in ({"LineId": a.id, "Status": "REJECTED"}, {"LineId": a.id, "Status": "DONE"}):
                with self.assertRaises(pcs.CancelRequestError) as ctx:
                    pcs.apply_erp_decision(db, request_id=rid, lines=[line])
                self.assertEqual(ctx.exception.status, 422)
            self.assertEqual(_status(db)["A1"], "PENDING")

    def test_rejected_line_can_be_requested_again(self):
        with _temp_db() as db:
            rid, a, _ = self._request(db)
            pcs.apply_erp_decision(db, request_id=rid, lines=[{"LineId": a.id, "Status": "REJECTED", "Remark": "no"}])
            res = pcs.create_cancel_request(db, line_ids=[a.id], created_by="E1", remark="retry")
            self.assertNotEqual(res["request_id"], rid)
            rec = db.get(ProcurementRecord, a.id)
            self.assertEqual(rec.cancellation_status, "PENDING")
            self.assertIsNone(rec.cancel_decision_remark)

    def test_requester_is_notified(self):
        with _temp_db() as db:
            u = User(email="e1@x.com", hashed_password="x", role="employee", emp_code="E1")
            db.add(u)
            db.commit()
            rid, a, _ = self._request(db, user_id=u.id)
            pcs.apply_erp_decision(db, request_id=rid, lines=[{"LineId": a.id, "Status": "APPROVED"}])
            n = db.query(Notification).one()
            self.assertEqual(n.user_id, u.id)
            self.assertIn(rid, n.title)

    def test_webhook_endpoint(self):
        with _temp_db() as db:
            rid, a, b = self._request(db)
            body = wh.PoCancelConfirmIn(
                RequestId=rid, ActionBy="PH", ActionAt="2026-12-14T11:30:00Z",
                Lines=[{"LineId": a.id, "Status": "APPROVED"}, {"LineId": b.id, "Status": "REJECTED", "Remark": "no"}],
            )
            out = wh.po_cancel_confirm(body, db=db)
            self.assertEqual(out["applied"], 2)
            with self.assertRaises(HTTPException) as ctx:
                wh.po_cancel_confirm(
                    wh.PoCancelConfirmIn(RequestId="HC-CXL-NOPE", Lines=[{"LineId": 1, "Status": "APPROVED"}]),
                    db=db,
                )
            self.assertEqual(ctx.exception.status_code, 404)


class LegacyPendingTests(unittest.TestCase):
    def _legacy(self, db, crm, po, at, by="E1", remark="old reason"):
        r = _po(db, crm=crm, po=po)
        r.cancellation_status = "PENDING"
        r.cancel_requested_by = by
        r.cancel_requested_at = at
        r.cancel_remark = remark
        db.commit()
        return r

    def test_old_pending_lines_get_request_ids_grouped_per_po(self):
        with _temp_db() as db:
            u = User(email="e1@x.com", hashed_password="x", role="employee", emp_code="E1")
            db.add(u)
            db.commit()
            t1 = datetime(2026, 8, 7, 11, 34, 40, 62284)
            a1 = self._legacy(db, "A1", "PO1", t1)
            a2 = self._legacy(db, "A2", "PO1", t1.replace(microsecond=99))  # same whole-PO cancel
            b1 = self._legacy(db, "B1", "PO2", datetime(2026, 9, 1, 10, 0))
            self.assertEqual(pcs.adopt_legacy_pending(db), 2)
            self.assertEqual(pcs.adopt_legacy_pending(db), 0)  # idempotent
            ra, ra2, rb = (db.get(ProcurementRecord, x.id) for x in (a1, a2, b1))
            self.assertEqual(ra.cancel_request_id, ra2.cancel_request_id)
            self.assertNotEqual(ra.cancel_request_id, rb.cancel_request_id)
            self.assertTrue(ra.cancel_request_id.startswith("HC-CXL-20260807-"))
            req = pcs.get_request(db, ra.cancel_request_id)
            self.assertEqual(req.line_ids, [a1.id, a2.id])
            self.assertEqual(req.remark, "old reason")
            self.assertEqual(req.created_by_user_id, u.id)
            self.assertIsNone(req.send_status)  # nothing sent automatically
            self.assertEqual(ra.cancellation_status, "PENDING")

    def test_adopted_lines_can_be_decided_by_the_erp(self):
        with _temp_db() as db:
            a = self._legacy(db, "A1", "PO1", datetime(2026, 8, 7, 11, 0))
            pcs.adopt_legacy_pending(db)
            rid = db.get(ProcurementRecord, a.id).cancel_request_id
            out = pcs.apply_erp_decision(db, request_id=rid, lines=[{"LineId": a.id, "Status": "APPROVED"}])
            self.assertEqual(out["applied"], 1)
            self.assertEqual(db.get(ProcurementRecord, a.id).cancellation_status, "CANCELLED")

    def test_resend_unsent_sends_only_open_unacknowledged_requests(self):
        with _temp_db() as db:
            a = self._legacy(db, "A1", "PO1", datetime(2026, 8, 7, 11, 0))
            b = self._legacy(db, "B1", "PO2", datetime(2026, 8, 8, 11, 0))
            pcs.adopt_legacy_pending(db)
            out = pcs.resend_unsent_requests(db)  # ERP not configured in tests
            self.assertEqual((out["requests"], out["sent"], out["failed"]), (2, 0, 2))
            rid_b = db.get(ProcurementRecord, b.id).cancel_request_id
            pcs.apply_erp_decision(db, request_id=rid_b, lines=[{"LineId": b.id, "Status": "REJECTED", "Remark": "no"}])
            self.assertEqual(pcs.resend_unsent_requests(db)["requests"], 1)  # b's request is closed
            self.assertIsNotNone(a.id)


class EmployeeEndpointTests(unittest.TestCase):
    def test_po_cancel_sets_pending_and_list_reflects_it(self):
        with _temp_db() as db:
            _po(db, crm="C1", owner="E1")
            _po(db, crm="C2", owner="E1")
            emp = User(email="e1@x.com", hashed_password="x", role="employee", emp_code="E1")
            out = ep.request_po_cancel("PO9", supplier_name="Acme", user=emp, db=db)
            self.assertEqual(out["cancellation_status"], "PENDING")
            self.assertEqual(out["records_updated"], 2)
            listing = ep.list_pos(user=emp, db=db)
            item = [p for p in listing.items if p.supplier_po_no == "PO9"][0]
            self.assertEqual(item.cancellation_status, "PENDING")

    def test_po_cancel_404_for_unowned_po(self):
        with _temp_db() as db:
            _po(db, crm="C1", owner="E2")
            emp = User(email="e1@x.com", hashed_password="x", role="employee", emp_code="E1")
            with self.assertRaises(HTTPException) as ctx:
                ep.request_po_cancel("PO9", supplier_name="Acme", user=emp, db=db)
            self.assertEqual(ctx.exception.status_code, 404)

    def test_batch_endpoint_is_scoped_to_own_lines(self):
        with _temp_db() as db:
            mine = _po(db, crm="M", owner="E1")
            theirs = _po(db, crm="T", owner="E2", po="PO7")
            emp = User(email="e1@x.com", hashed_password="x", role="employee", emp_code="E1")
            out = ep.create_cancel_request(ep.CancelRequestIn(line_ids=[mine.id], remark="x"), user=emp, db=db)
            self.assertEqual(out["records_updated"], 1)
            with self.assertRaises(HTTPException) as ctx:
                ep.create_cancel_request(ep.CancelRequestIn(line_ids=[theirs.id], remark="x"), user=emp, db=db)
            self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
