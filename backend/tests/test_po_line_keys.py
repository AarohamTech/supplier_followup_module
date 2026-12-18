"""ERP line keys on PO cancel requests (docs/PO_CANCEL_ERP_API_v2.md, "Line keys").

PO not generated (CancelLevel INDENT): RefTrnNo + CustMaterialCode required,
PoRefTrnNo / PoMaterialCode sent as null. PO generated (CancelLevel PO): all four
required. A line missing a required key is never sent, on create or on resend.
"""
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import PoCancelRequest, ProcurementRecord
from app.services import crm_ingest_service as ingest
from app.services import po_cancel_service as pcs
from app.services import po_line_keys as lk
from app.services.crm_config import CrmConfig

CFG = CrmConfig(base_url="http://crm.test:8599", desk_id="102", login_email="u@x",
                login_password="p", device_id="102")


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    with patch("app.services.crm_config.get_current_crm_config", return_value=None):
        try:
            yield db
        finally:
            db.close()
            engine.dispose()


def _line(db, crm="C1", **over):
    fields = dict(
        crm_no=crm, material_name=f"M-{crm}", supplier_po_no="010000", supplier_name="SHRI TRADING CO.",
        po_status="APPROVED", owner_emp_code="E1", po_trn_no="102262770111004959",
        ref_trn_no="118262770111010000", cust_material_code=1010337409, po_material_code=1010388528,
    )
    r = ProcurementRecord(**{**fields, **over})
    db.add(r)
    db.commit()
    return r


def _not_generated(db, crm="NG", **over):
    return _line(db, crm, po_status="NOT GENERATED", supplier_name=None, po_trn_no="0",
                 po_material_code=None, **over)


def _sent_line(db, rid):
    return pcs.preview_erp_payload(db, rid)["Lines"][0]


class KeyParsingTests(unittest.TestCase):
    def test_zero_and_blank_become_null(self):
        self.assertEqual(lk.keys_from_raw({"RefTrnNo": "118262770111004078", "CustMaterialCode": 1011010201,
                                           "PoMaterialCode": 0}),
                         {"ref_trn_no": "118262770111004078", "cust_material_code": 1011010201,
                          "po_material_code": None})
        self.assertEqual(lk.keys_from_raw({"RefTrnNo": "", "CustMaterialCode": "0", "PoMaterialCode": "x"}),
                         {"ref_trn_no": None, "cust_material_code": None, "po_material_code": None})
        self.assertEqual(lk.to_code("1010388528"), 1010388528)
        self.assertIsNone(lk.to_trn("0"))


class CreateTests(unittest.TestCase):
    def test_po_line_sends_all_four_keys(self):
        with _temp_db() as db:
            r = _line(db)
            rid = pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")["request_id"]
            line = _sent_line(db, rid)
        self.assertEqual({k: line[k] for k in pcs.LINE_KEY_FIELDS}, {
            "CancelLevel": "PO", "TrnNo": None, "RefTrnNo": "118262770111010000",
            "CustMaterialCode": 1010337409,
            "PoRefTrnNo": "102262770111004959", "PoMaterialCode": 1010388528,
        })

    def test_trn_no_is_sent_from_the_desk_row(self):
        with _temp_db() as db:
            r = _line(db, crm_raw={"TrnNo": "102262770111004959"})
            ng = _not_generated(db, crm_raw={"TrnNo": 0})
            rid = pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")["request_id"]
            ng_rid = pcs.create_cancel_request(db, line_ids=[ng.id], created_by="E1", remark="x")["request_id"]
            self.assertEqual(_sent_line(db, rid)["TrnNo"], "102262770111004959")
            self.assertIsNone(_sent_line(db, ng_rid)["TrnNo"])  # 0 in the feed: null, not "0"

    def test_missing_trn_no_does_not_block_the_request(self):
        with _temp_db() as db:
            r = _line(db, crm_raw=None)
            rid = pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")["request_id"]
            self.assertIsNone(_sent_line(db, rid)["TrnNo"])

    def test_not_generated_line_is_allowed_as_indent_with_null_po_fields(self):
        with _temp_db() as db:
            r = _not_generated(db)
            rid = pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")["request_id"]
            line = _sent_line(db, rid)
        self.assertEqual(line["CancelLevel"], "INDENT")
        self.assertEqual((line["RefTrnNo"], line["CustMaterialCode"]), ("118262770111010000", 1010337409))
        self.assertIsNone(line["PoRefTrnNo"])  # not "0"
        self.assertIsNone(line["PoMaterialCode"])  # not 0

    def test_not_generated_line_without_customer_material_code_is_blocked(self):
        with _temp_db() as db:
            r = _not_generated(db, cust_material_code=None)
            with self.assertRaises(pcs.CancelRequestError) as ctx:
                pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")
            self.assertEqual(ctx.exception.status, 409)
            self.assertTrue(ctx.exception.lines[0]["reason"].startswith("missing CustMaterialCode "))
            self.assertIsNone(db.get(ProcurementRecord, r.id).cancellation_status)

    def test_po_line_without_po_material_code_is_blocked(self):
        with _temp_db() as db:
            r = _line(db, po_material_code=None)
            with self.assertRaises(pcs.CancelRequestError) as ctx:
                pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")
            self.assertTrue(ctx.exception.lines[0]["reason"].startswith("missing PoMaterialCode "))

    def test_keys_fall_back_to_the_raw_desk_row(self):
        raw = {"RefTrnNo": "118262770111010000", "CustMaterialCode": 1010337409,
               "PoRefTrnNo": "102262770111004959", "PoMaterialCode": 1010388528}
        with _temp_db() as db:
            r = _line(db, ref_trn_no=None, cust_material_code=None, po_material_code=None, crm_raw=raw)
            self.assertEqual(lk.missing_keys(lk.line_keys(r)), [])


class FreezeAndResendTests(unittest.TestCase):
    def test_keys_are_frozen_when_the_request_is_raised(self):
        with _temp_db() as db:
            r = _line(db)
            rid = pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")["request_id"]
            r.cust_material_code = None  # e.g. the line later leaves the CRM feed
            r.po_material_code = None
            db.commit()
            line = _sent_line(db, rid)
        self.assertEqual((line["CustMaterialCode"], line["PoMaterialCode"]), (1010337409, 1010388528))

    def test_resend_refuses_lines_missing_keys_and_sends_nothing(self):
        # Old requests (no frozen keys) whose lines never had codes, like the
        # four company-102 lines raised in August 2026: never resent.
        with _temp_db() as db:
            r = _line(db, ref_trn_no=None, cust_material_code=None, po_material_code=None,
                      cancellation_status="PENDING", cancel_request_id="HC-CXL-20260807-00001")
            db.add(PoCancelRequest(request_id="HC-CXL-20260807-00001", line_ids=[r.id], status="OPEN"))
            db.commit()
            with patch("requests.post") as post:
                with self.assertRaises(pcs.CancelRequestError) as ctx:
                    pcs.resend_cancel_request(db, "HC-CXL-20260807-00001")
                post.assert_not_called()
            self.assertEqual(ctx.exception.status, 409)
            self.assertEqual(db.get(ProcurementRecord, r.id).cancellation_status, "PENDING")  # untouched

    def test_resend_freezes_keys_of_old_requests(self):
        with _temp_db() as db:
            r = _line(db, cancellation_status="PENDING", cancel_request_id="HC-CXL-20261213-00022")
            db.add(PoCancelRequest(request_id="HC-CXL-20261213-00022", line_ids=[r.id], status="OPEN"))
            db.commit()
            pcs.resend_cancel_request(db, "HC-CXL-20261213-00022")  # ERP not configured: not sent
            req = pcs.get_request(db, "HC-CXL-20261213-00022")
        self.assertEqual(req.line_keys[str(r.id)]["CustMaterialCode"], 1010337409)

    def test_trn_no_is_frozen_with_the_keys(self):
        with _temp_db() as db:
            r = _line(db, crm_raw={"TrnNo": "102262770111004959"})
            rid = pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")["request_id"]
            r.crm_raw = {"TrnNo": "999"}  # a later feed row must not change a resend
            db.commit()
            self.assertEqual(_sent_line(db, rid)["TrnNo"], "102262770111004959")

    def test_keys_frozen_before_trn_no_read_it_from_the_desk_row(self):
        with _temp_db() as db:
            r = _line(db, crm_raw={"TrnNo": "102262770111004959"})
            rid = pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")["request_id"]
            req = pcs.get_request(db, rid)
            old = {k: {kk: vv for kk, vv in v.items() if kk != "TrnNo"} for k, v in req.line_keys.items()}
            req.line_keys = old
            db.commit()
            self.assertEqual(_sent_line(db, rid)["TrnNo"], "102262770111004959")


class _Resp:
    def __init__(self, status_code, body):
        self.status_code, self._body, self.text = status_code, body, str(body)

    def json(self):
        return self._body


class ErpReplyTests(unittest.TestCase):
    def _send(self, body):
        with _temp_db() as db:
            r = _line(db)
            with (
                patch("app.services.crm_config.get_current_crm_config", return_value=CFG),
                patch("app.services.crm_ingest_service.get_token", return_value="tok"),
                patch("requests.post", return_value=_Resp(200, body)),
            ):
                out = pcs.create_cancel_request(db, line_ids=[r.id], created_by="E1", remark="x")
            return out, pcs.get_request(db, out["request_id"])

    def test_erp_request_no_is_read_from_the_data_envelope(self):
        out, req = self._send({"data": {"ErpRequestNo": 202600068}, "success": True, "message": "Success"})
        self.assertTrue(out["external"]["raised"])
        self.assertEqual((req.send_status, req.erp_request_no), ("SENT", "202600068"))

    def test_success_false_is_a_failure_with_the_erp_message(self):
        out, req = self._send({"data": None, "success": False, "message": "Line not found"})
        self.assertFalse(out["external"]["raised"])
        self.assertEqual(req.send_status, "FAILED")
        self.assertEqual(req.send_error, "ERP refused: Line not found")


class FillTests(unittest.TestCase):
    def test_backfill_fills_from_crm_raw_and_skips_rows_without_it(self):
        raw = {"RefTrnNo": "118262770111004078", "CustMaterialCode": 1011010201, "PoMaterialCode": 0}
        with _temp_db() as db:
            a = _line(db, "A", ref_trn_no=None, cust_material_code=None, po_material_code=None, crm_raw=raw)
            b = _line(db, "B", ref_trn_no=None, cust_material_code=None, po_material_code=None)
            self.assertEqual(lk.backfill_line_keys(db), 1)
            a, b = db.get(ProcurementRecord, a.id), db.get(ProcurementRecord, b.id)
        self.assertEqual((a.ref_trn_no, a.cust_material_code, a.po_material_code),
                         ("118262770111004078", 1011010201, None))
        self.assertEqual((b.ref_trn_no, b.cust_material_code), (None, None))

    def test_qty_feed_fills_a_missing_po_material_code(self):
        row = {"TrnNo": "102262770111000989", "MaterialName": "OIL - MOBIL OIL DTE 24 VG 32",
               "MaterialCode": 1010308985, "PoQty": 210.0, "GrnQty": 208.0, "PendQty": 2.0}
        with _temp_db() as db:
            r = _line(db, material_name="OIL - MOBIL OIL DTE 24 VG 32", po_trn_no="102262770111000989",
                      po_material_code=None)
            with patch.object(ingest, "fetch_qty_list", return_value=[row]):
                stats = ingest.sync_quantities(db, CFG)
            db.refresh(r)
        self.assertEqual(r.po_material_code, 1010308985)
        self.assertEqual(stats["codes"], 1)

    def test_ingest_maps_the_keys_from_the_desk_row(self):
        vals = ingest._col_values({
            "crm_no": "C", "material_name": "M", "supplier_po_no": "P",
            "crm_raw": {"RefTrnNo": "118262770111004078", "CustMaterialCode": 1011010201, "PoMaterialCode": 0},
        })
        self.assertEqual((vals["ref_trn_no"], vals["cust_material_code"], vals["po_material_code"]),
                         ("118262770111004078", 1011010201, None))


if __name__ == "__main__":
    unittest.main()
