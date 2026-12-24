"""The Account Workload sheet lists every company's requests in one sheet.

Each company keeps its requests in its own Postgres schema. Here two separate
SQLite databases stand in for two company schemas (request ids repeat across
them, as they do in production), and the merge is checked: list order and
paging, the company tag on every row, the summary cards and the Excel export.
"""
import io
import os
import unittest
from datetime import datetime
from decimal import Decimal

os.environ.setdefault("JWT_SECRET", "test-secret")

from openpyxl import load_workbook  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.database import Base  # noqa: E402
from app.models.payment_request import PaymentRequest  # noqa: E402
from app.services import payment_request_service as svc  # noqa: E402


def _db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def _request(db, no, supplier, amount, when, **extra):
    r = PaymentRequest(
        request_no=no, stage="SUBMITTED", requested_by_user_id=1, requested_by_name="VIJAY B PARIT",
        requested_by_kind="staff", supplier_name=supplier, requested_amount=Decimal(amount),
        submitted_at=when, **extra,
    )
    db.add(r)
    db.commit()
    return r


class SheetAcrossCompaniesTests(unittest.TestCase):
    def setUp(self):
        self.tech, self.ent = _db(), _db()
        # Both companies have a request with id 1 and number PR-00001.
        _request(self.tech, "PR-00001", "TECH SUPPLIER", 1000, datetime(2026, 12, 20, 10, 0))
        _request(self.ent, "PR-00001", "ENT SUPPLIER A", 2000, datetime(2026, 12, 22, 10, 0))
        _request(self.ent, "PR-00002", "ENT SUPPLIER B", 3000, datetime(2026, 12, 24, 10, 0), payment_status="DONE")
        self.srcs = [svc.SheetSource("102", "Hariom Tech", self.tech), svc.SheetSource("101", "Enterprise", self.ent)]

    def tearDown(self):
        self.tech.close()
        self.ent.close()

    def test_list_merges_every_company_newest_first(self):
        out = svc.list_for_sheet(self.srcs, {}, page=1, size=100)
        self.assertEqual(out["total"], 3)
        self.assertEqual([(i["supplier_name"], i["company_key"], i["company_label"]) for i in out["items"]], [
            ("ENT SUPPLIER B", "101", "Enterprise"),
            ("ENT SUPPLIER A", "101", "Enterprise"),
            ("TECH SUPPLIER", "102", "Hariom Tech"),
        ])
        # Paging and other sorts work over the merged rows.
        page2 = svc.list_for_sheet(self.srcs, {}, page=2, size=2)
        self.assertEqual([i["supplier_name"] for i in page2["items"]], ["TECH SUPPLIER"])
        by_amount = svc.list_for_sheet(self.srcs, {}, sort="amount")
        self.assertEqual([i["requested_amount"] for i in by_amount["items"]], [1000, 2000, 3000])
        # Filters apply in every company.
        only = svc.list_for_sheet(self.srcs, {"supplier": "ENT SUPPLIER A"})
        self.assertEqual([(i["supplier_name"], i["company_key"]) for i in only["items"]], [("ENT SUPPLIER A", "101")])

    def test_one_company_still_tags_its_rows(self):
        out = svc.list_for_sheet(self.srcs[1:], {})
        self.assertEqual({i["company_key"] for i in out["items"]}, {"101"})

    def test_summary_counts_every_company(self):
        s = svc.summary_for_sheet(self.srcs, {"date_from": datetime(2026, 12, 1).date()})
        self.assertEqual(s["cards"]["total"], 3)
        self.assertEqual(s["cards"]["done"], 1)
        self.assertEqual(s["amounts"]["total"], 6000.0)
        self.assertEqual(s["amounts"]["done"], 3000.0)
        # The live-update token moves when any company changes.
        before = s["change_token"]
        _request(self.tech, "PR-00002", "NEW TECH", 500, datetime(2026, 12, 24, 12, 0))
        self.assertNotEqual(svc.sheet_change_token(self.srcs), before)

    def test_export_lists_every_company(self):
        wb = load_workbook(io.BytesIO(svc.export_sheet(self.srcs, {})))
        ws = wb["Advance Payment Sheet"]
        header = [c.value for c in ws[1]]
        rows = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
        sup, co = header.index("SUPPLIER NAME"), header.index("H-Connect Company")
        self.assertEqual([(r[sup], r[co]) for r in rows], [
            ("TECH SUPPLIER", "Hariom Tech"), ("ENT SUPPLIER A", "Enterprise"), ("ENT SUPPLIER B", "Enterprise"),
        ])


if __name__ == "__main__":
    unittest.main()
