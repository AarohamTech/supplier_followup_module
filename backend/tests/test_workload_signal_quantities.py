"""Workload Report → By customer → click a signal count (e.g. BLACK): the detail
list with buyer, supplier, PO and PO / GRN / invoiced / leftover quantities.

In-memory SQLite — production data untouched."""
from __future__ import annotations

import asyncio
import io
import os
import unittest

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_workload_signal_qty.sqlite")

from fastapi import HTTPException  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.database import Base  # noqa: E402
from app.models import ProcurementRecord, SupplierMaster  # noqa: E402,F401
from app.models.asn import Asn, AsnItem  # noqa: E402
from app.routers import reports  # noqa: E402
from app.services import user_service  # noqa: E402

CUST = "KASTURI FOUNDRY"


class SignalQuantityTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", future=True, poolclass=StaticPool,
                                    connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)()
        db = self.db
        sup = SupplierMaster(supplier_name="ALFA TOOLINGS", is_active=True)
        db.add(sup)
        db.commit()
        user_service.create_user(db, email="prath@corp.com", password="x" * 8, role="user",
                                 emp_code="1010000302", username="prath",
                                 full_name="PRATHAMESH DIXIT")

        def line(crm, po, supplier, signal, owner=None, po_qty=None, grn=None, qty=None, **kw):
            rec = ProcurementRecord(
                crm_no=crm, supplier_po_no=po, material_name=f"Item {crm}",
                supplier_name=supplier, customer_name=CUST, signal=signal,
                owner_emp_code=owner, po_qty=po_qty, grn_qty=grn, qty=qty, uom="NOS", **kw)
            db.add(rec)
            return rec

        self.b1 = line("C1", "PO-2", "ALFA TOOLINGS", "BLACK", "1010000302", 100, 40)
        self.b2 = line("C2", "PO-1", "ALFA TOOLINGS", "BLACK", "1010000302", 10, 0)
        self.b3 = line("C3", "PO-3", "BETA STEELS", "black", None, None, None, qty=7)  # no buyer; qty fallback
        line("C4", "PO-4", "ALFA TOOLINGS", "RED", "1010000302", 5, 0)              # other signal
        line("C5", "PO-5", "ALFA TOOLINGS", "BLACK", "1010000302", 9, 9,
             receipt_status="COMPLETED")                                            # closed line: not counted
        db.commit()

        def asn(no, status, items):
            a = Asn(asn_no=no, supplier_id=sup.id, supplier_po_no="PO-2", status=status)
            db.add(a)
            db.flush()
            for rec_id, qty, inv in items:
                db.add(AsnItem(asn_id=a.id, procurement_record_id=rec_id,
                               material_name="x", qty_shipped=qty, invoice_no=inv))
        asn("ASN-1", "IN_TRANSIT", [(self.b1.id, 30, "INV-1")])
        asn("ASN-2", "DELIVERED", [(self.b1.id, 15, "INV-2"), (self.b2.id, 4, None)])  # no invoice no.
        asn("ASN-3", "CANCELLED", [(self.b1.id, 50, "INV-3")])                         # cancelled
        asn("ASN-4", "DRAFT", [(self.b2.id, 6, "INV-4")])                              # not submitted
        db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_count_matches_table_black_count(self):
        data = reports.workload_report(db=self.db)
        cust = next(c for c in data["customers"] if c["customer_name"] == CUST)
        detail = reports.workload_customer_signal_lines(name=CUST, signal="BLACK", db=self.db)
        self.assertEqual(detail["count"], cust["pos"]["black"])
        self.assertEqual(detail["count"], 3)
        self.assertEqual({r["signal"].upper() for r in detail["rows"]}, {"BLACK"})

    def test_quantities_buyer_and_order(self):
        d = reports.workload_customer_signal_lines(name=CUST.lower(), signal="black", db=self.db)
        rows = {r["supplier_po_no"]: r for r in d["rows"]}
        b1 = rows["PO-2"]
        self.assertEqual(b1["buyer_name"], "PRATHAMESH DIXIT")
        self.assertEqual(b1["buyer_emp_code"], "1010000302")
        self.assertEqual((b1["po_qty"], b1["grn_qty"]), (100.0, 40.0))
        self.assertEqual(b1["invoiced_qty"], 45.0)      # 30 + 15; cancelled/draft excluded
        self.assertEqual(b1["leftover_qty"], 60.0)      # PO 100 − GRN 40
        b2 = rows["PO-1"]
        self.assertEqual((b2["invoiced_qty"], b2["leftover_qty"]), (0.0, 10.0))  # no invoice no. / draft
        b3 = rows["PO-3"]
        self.assertIsNone(b3["buyer_name"])
        self.assertEqual((b3["po_qty"], b3["leftover_qty"]), (7.0, 7.0))       # qty fallback
        # Customer → buyer → supplier → PO order; unknown buyer last.
        self.assertEqual([r["supplier_po_no"] for r in d["rows"]], ["PO-1", "PO-2", "PO-3"])
        self.assertEqual(d["totals"], {"po_qty": 117.0, "grn_qty": 40.0,
                                       "invoiced_qty": 45.0, "leftover_qty": 77.0})

    def test_leftover_never_negative(self):
        self.b2.grn_qty = 50  # over-received
        self.db.commit()
        d = reports.workload_customer_signal_lines(name=CUST, signal="BLACK", db=self.db)
        b2 = next(r for r in d["rows"] if r["supplier_po_no"] == "PO-1")
        self.assertEqual(b2["leftover_qty"], 0.0)

    def test_unknown_customer_404(self):
        with self.assertRaises(HTTPException) as e:
            reports.workload_customer_signal_lines(name="NOBODY", signal="BLACK", db=self.db)
        self.assertEqual(e.exception.status_code, 404)

    def test_export_has_quantity_sheet_when_filtered(self):
        resp = reports.workload_customer_export(name=CUST, signal="BLACK", db=self.db)

        async def _collect():
            return b"".join([c async for c in resp.body_iterator])
        wb = load_workbook(io.BytesIO(asyncio.run(_collect())))
        self.assertIn("Black Quantities", wb.sheetnames)
        ws = wb["Black Quantities"]
        self.assertEqual(ws.max_row, 4)  # header + 3 black lines
        self.assertEqual([c.value for c in ws[1]][7:],
                         ["PO Qty", "GRN Qty", "Leftover Qty (PO - GRN)", "Invoiced Qty (ASN)"])
        # Unfiltered export is unchanged.
        resp2 = reports.workload_customer_export(name=CUST, signal=None, db=self.db)

        async def _collect2():
            return b"".join([c async for c in resp2.body_iterator])
        self.assertEqual(load_workbook(io.BytesIO(asyncio.run(_collect2()))).sheetnames,
                         ["Summary", "PO Lines"])

    def test_pending_rows_have_buyer_and_qty(self):
        d = reports.workload_customer_detail(name=CUST, signal="BLACK", db=self.db)
        self.assertEqual(len(d["pending_pos"]), d["pos"]["black"])
        row = next(x for x in d["pending_pos"] if x["supplier_po_no"] == "PO-2")
        self.assertEqual((row["buyer_name"], row["buyer_emp_code"]), ("PRATHAMESH DIXIT", "1010000302"))
        self.assertEqual((row["po_qty"], row["grn_qty"], row["leftover_qty"]), (100.0, 40.0, 60.0))

    def test_signal_split_adds_up_to_pending(self):
        from app.models import ProcurementRecord
        # A pending line without a signal, and a dispatched (not pending) BLACK line.
        self.db.add(ProcurementRecord(crm_no="C6", supplier_po_no="PO-6", material_name="m",
                                      supplier_name="ALFA TOOLINGS", customer_name=CUST, signal=None))
        self.db.add(ProcurementRecord(crm_no="C7", supplier_po_no="PO-7", material_name="m",
                                      supplier_name="ALFA TOOLINGS", customer_name=CUST,
                                      signal="BLACK", po_status="DISPATCHED"))
        self.db.commit()
        p = reports.workload_customer_detail(name=CUST, db=self.db)["pos"]
        self.assertEqual(p["green"] + p["yellow"] + p["red"] + p["black"] + p["no_signal"], p["pending"])
        self.assertEqual((p["black"], p["no_signal"]), (3, 1))  # dispatched BLACK not counted
        d = reports.workload_customer_detail(name=CUST, signal="BLACK", db=self.db)
        self.assertEqual(len(d["pending_pos"]), 3)
        self.assertEqual(reports.workload_customer_signal_lines(name=CUST, signal="BLACK", db=self.db)["count"], 3)

    def test_staff_roles_only(self):
        from fastapi.testclient import TestClient

        from app.core.deps import get_current_user
        from app.database import get_db
        from app.main import app
        staff = user_service.create_user(self.db, email="u@corp.com", password="x" * 8,
                                         role="manager", username="mgr")
        viewer = user_service.create_user(self.db, email="v@corp.com", password="x" * 8,
                                          role="viewer", username="vw")
        admin = user_service.create_user(self.db, email="a@corp.com", password="x" * 8,
                                         role="admin", username="adm")
        app.dependency_overrides[get_db] = lambda: self.db
        try:
            c = TestClient(app)
            url = f"/api/reports/workload/customer-detail/signal-lines?name={CUST}&signal=BLACK"
            app.dependency_overrides[get_current_user] = lambda: viewer
            self.assertEqual(c.get(url).status_code, 403)
            app.dependency_overrides[get_current_user] = lambda: staff
            self.assertEqual(c.get(url).status_code, 200)
            app.dependency_overrides[get_current_user] = lambda: admin
            r = c.get(url)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["count"], 3)
        finally:
            app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()


class CustomerPoColumnTests(unittest.TestCase):
    """Customer workload export: no separate "PO No" column; "Customer PO No"
    shows the last 6 characters as text (leading zeros kept)."""

    setUp = SignalQuantityTests.setUp
    tearDown = SignalQuantityTests.tearDown

    def test_po_lines_sheet_short_customer_po(self):
        self.b1.po_no = "118262770111005049"
        self.db.commit()
        resp = reports.workload_customer_export(name=CUST, signal=None, db=self.db)

        async def _collect():
            return b"".join([c async for c in resp.body_iterator])
        ws = load_workbook(io.BytesIO(asyncio.run(_collect())))["PO Lines"]
        headers = [c.value for c in ws[1]]
        self.assertNotIn("PO No", headers)
        self.assertEqual(headers.count("Customer PO No"), 1)
        col = headers.index("Customer PO No")
        by_material = {r[headers.index("Material")]: r[col]
                       for r in ws.iter_rows(min_row=2, values_only=True)}
        self.assertEqual(by_material["Item C1"], "005049")   # text, zeros kept
        self.assertEqual(by_material["Item C2"], "PO-1")     # no customer PO: own PO no
        self.assertEqual(self.b1.po_no, "118262770111005049")  # DB value untouched

    def test_other_exports_keep_po_no(self):
        self.assertEqual(reports._PENDING_PO_HEADERS[0], "PO No")


class OverallSignalDrillDownTests(unittest.TestCase):
    """Overview → "Overall PO signal mix" → click a count (e.g. Black 420): the
    follow-up report of exactly those lines across every customer/supplier."""

    setUp = SignalQuantityTests.setUp
    tearDown = SignalQuantityTests.tearDown

    def _add_no_customer_black(self):
        from app.models import ProcurementRecord
        self.db.add(ProcurementRecord(crm_no="C8", supplier_po_no="PO-8", material_name="Loose",
                                      supplier_name="GAMMA CASTINGS", customer_name=None,
                                      signal="BLACK", owner_emp_code="1010000302",
                                      followup_count=2))
        self.db.commit()

    def test_list_equals_overview_count_including_lines_without_customer(self):
        self._add_no_customer_black()
        overall = reports.workload_report(db=self.db)["overall"]["pos"]
        d = reports.workload_signal_detail(signal="black", db=self.db)
        self.assertEqual(d["signal"], "BLACK")
        self.assertEqual(d["count"], overall["black"])
        self.assertEqual(d["count"], 4)  # 3 for the customer + 1 with no customer
        self.assertEqual(len(d["pending_pos"]), d["count"])
        self.assertEqual({r["signal"].upper() for r in d["pending_pos"]}, {"BLACK"})
        self.assertEqual(d["suppliers"], 3)
        self.assertEqual(d["customers"], 1)
        self.assertEqual(d["buyers"], 1)
        self.assertEqual(d["followups"], 2)
        self.assertEqual(d["never_followed_up"], 3)
        # The quantity view lists the same lines.
        q = reports.workload_signal_lines(signal="BLACK", db=self.db)
        self.assertEqual(q["count"], d["count"])
        # Every signal adds up to the overview split.
        for s in ("GREEN", "YELLOW", "RED", "BLACK"):
            self.assertEqual(reports.workload_signal_detail(signal=s, db=self.db)["count"],
                             overall[s.lower()], s)

    def test_unknown_signal_is_refused(self):
        for bad in ("", "BLUE", "ALL"):
            with self.assertRaises(HTTPException) as e:
                reports.workload_signal_detail(signal=bad, db=self.db)
            self.assertEqual(e.exception.status_code, 422)

    def test_export(self):
        self._add_no_customer_black()
        resp = reports.workload_signal_export(signal="BLACK", db=self.db)

        async def _collect():
            return b"".join([c async for c in resp.body_iterator])
        wb = load_workbook(io.BytesIO(asyncio.run(_collect())))
        self.assertEqual(wb.sheetnames, ["Summary", "Black PO Lines", "Black Quantities"])
        lines = wb["Black PO Lines"]
        self.assertEqual(lines.max_row, 5)  # header + 4 black lines
        headers = [c.value for c in lines[1]]
        for h in ("PO No", "Buyer", "Supplier", "Days Overdue", "Follow-ups", "Commitment Date"):
            self.assertIn(h, headers)
        self.assertEqual(wb["Black Quantities"].max_row, 5)
        self.assertIn("black-pos", resp.headers["content-disposition"])

    def test_customer_drilldown_still_names_the_customer(self):
        d = reports.workload_customer_signal_lines(name=CUST, signal="BLACK", db=self.db)
        self.assertEqual(d["customer_name"], CUST)
        self.assertEqual(d["count"], 3)
