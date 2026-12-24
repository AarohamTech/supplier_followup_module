"""Incoming supplier mail -> the right PO (Communication Hub subject / PO matching).

A reply is filed under the PO named in its SUBJECT, then in what the supplier
wrote in this mail, and only then anywhere in the quoted history; within one
text the first PO number wins. An unknown sender never matches a recycled
counter or a document number shared by several suppliers.
"""
import unittest
from contextlib import contextmanager

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import CommunicationMessage, ProcurementRecord, SupplierEmail, SupplierMaster
from app.services import communication_message_service as ms
from app.services import mail_parser_service as mp
from app.workers import mail_fetch_worker

SUP = "KENNAMETAL INDIA LIMITED"


@contextmanager
def _temp_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _rec(db, ref, counter, supplier=SUP):
    r = ProcurementRecord(
        crm_no=f"C-{ref}-{supplier[:3]}", material_name=f"M {ref}",
        supplier_po_no=counter, po_short_ref=ref, supplier_name=supplier,
    )
    db.add(r)
    db.commit()
    return r


def _link(db, subject, body, supplier=SUP):
    parsed = mp.parse_email(db, subject, body)
    return ms.find_procurement_record(db, parsed["supplier_po_no"], subject, body, supplier_name=supplier)


QUOTED = (
    "Material ready, dispatch Monday.\r\n\r\n"
    "-----Original Message-----\r\n"
    "Subject: PO 2627-003893\r\n"
    "Please also confirm PO No. 2627-003759 separately.\r\n"
)


class ParserTests(unittest.TestCase):
    def _po(self, subject, body=""):
        with _temp_db() as db:
            return mp.parse_email(db, subject, body)["supplier_po_no"]

    def test_hub_reply_subjects_are_read(self):
        self.assertEqual(self._po("Re: PO 2627-003893"), "2627-003893")
        self.assertEqual(self._po("RE: Re: PO 2627-003893"), "2627-003893")
        self.assertEqual(self._po("re: po 2627-003893"), "2627-003893")

    def test_existing_formats_still_read(self):
        self.assertEqual(
            self._po("RE: Urgent PO Follow-up | PO No. 2627-003759 | 3 material(s) | X"), "2627-003759"
        )
        self.assertEqual(self._po("FW: PO-2627-003759 dispatch"), "2627-003759")
        self.assertEqual(self._po("PO: 2627-003759"), "2627-003759")

    def test_words_after_po_are_not_a_number(self):
        self.assertIsNone(self._po("PO Follow-up for this week"))
        self.assertIsNone(self._po("PO 3 materials pending"))

    def test_subject_wins_over_a_po_quoted_in_the_body(self):
        self.assertEqual(self._po("Re: PO 2627-003893", "PO No. 2627-003759 is ready"), "2627-003893")

    def test_body_used_when_subject_has_no_po(self):
        self.assertEqual(self._po("Dispatch update", "Regarding PO No. 2627-003759"), "2627-003759")

    def test_quoted_history_is_not_the_new_text(self):
        self.assertEqual(mp.primary_reply_section(QUOTED), "Material ready, dispatch Monday.")


class MatchingTests(unittest.TestCase):
    def test_reply_goes_to_the_subject_po_not_a_quoted_one(self):
        # The reproduced bug: filed under 2627-003759 although the subject says 2627-003893.
        for order in (("2627-003893", "2627-003759"), ("2627-003759", "2627-003893")):
            with _temp_db() as db:
                recs = {ref: _rec(db, ref, f"00{i}791") for i, ref in enumerate(order)}
                got = _link(db, "Re: PO 2627-003893", QUOTED)
                self.assertEqual(got.id, recs["2627-003893"].id, order)

    def test_new_text_wins_over_quoted_history(self):
        with _temp_db() as db:
            a = _rec(db, "2627-003759", "007396")
            b = _rec(db, "2627-003893", "007791")
            body = "Dispatching 2627-003893 tomorrow.\r\nFrom: Purchase <po@ours.test>\r\nAbout 2627-003759"
            self.assertEqual(_link(db, "Dispatch update", body).id, b.id)
            self.assertNotEqual(b.id, a.id)

    def test_first_po_in_the_text_wins(self):
        with _temp_db() as db:
            _rec(db, "2627-003759", "007396")
            b = _rec(db, "2627-003893", "007791")
            body = "Ready: 2627-003893. Next week: 2627-003759."
            self.assertEqual(_link(db, "Dispatch update", body).id, b.id)

    def test_counter_quoted_by_a_known_supplier_still_matches(self):
        with _temp_db() as db:
            r = _rec(db, "2627-003893", "007791")
            self.assertEqual(_link(db, "Status", "Your order 007791 is packed").id, r.id)

    def test_unknown_sender_never_matches_a_recycled_counter(self):
        with _temp_db() as db:
            _rec(db, "2627-003759", "007396", supplier=SUP)
            _rec(db, "2627-004100", "007396", supplier="ALFA TOOLINGS")
            self.assertIsNone(_link(db, "Re: dispatch", "Your PO 007396 is ready", supplier=None))
            self.assertIsNone(ms.find_procurement_record(db, "007396", "x", "y", supplier_name=None))

    def test_unknown_sender_matches_a_unique_document_number(self):
        with _temp_db() as db:
            r = _rec(db, "2627-003759", "007396")
            self.assertEqual(_link(db, "Re: PO 2627-003759", "ok", supplier=None).id, r.id)

    def test_unknown_sender_skips_a_document_number_of_two_suppliers(self):
        with _temp_db() as db:
            _rec(db, "2627-003759", "007396", supplier=SUP)
            _rec(db, "2627-003759", "008000", supplier="ALFA TOOLINGS")
            self.assertIsNone(_link(db, "Re: PO 2627-003759", "ok", supplier=None))


class EndToEndTests(unittest.TestCase):
    def test_fetched_reply_is_stored_under_the_subject_po(self):
        with _temp_db() as db:
            s = SupplierMaster(supplier_name=SUP)
            db.add(s)
            db.commit()
            db.add(SupplierEmail(
                supplier_id=s.id, supplier_name=SUP, to_emails=["sales@kmt.test"],
                cc_emails=[], bcc_emails=[], escalation_emails=[], is_active=True,
            ))
            db.commit()
            _rec(db, "2627-003759", "007396")
            right = _rec(db, "2627-003893", "007791")
            raw = (
                b"From: Kennametal Sales <sales@kmt.test>\r\n"
                b"To: stores@ours.test\r\n"
                b"Subject: RE: Re: PO 2627-003893\r\n"
                b"Message-ID: <r1@kmt.test>\r\n"
                b"Date: Mon, 21 Dec 2026 10:00:00 +0000\r\n"
                b"\r\n" + QUOTED.encode()
            )
            out = mail_fetch_worker._process_one(db, b"1", raw)
            self.assertEqual(out["procurement_record_id"], right.id)
            msg = db.scalars(select(CommunicationMessage).where(
                CommunicationMessage.message_uid == "<r1@kmt.test>")).one()
            self.assertEqual(msg.subject, "RE: Re: PO 2627-003893")
            self.assertEqual((msg.procurement_record_id, msg.supplier_po_no), (right.id, "007791"))


if __name__ == "__main__":
    unittest.main()
