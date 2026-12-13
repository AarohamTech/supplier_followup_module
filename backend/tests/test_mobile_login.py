"""Android app login: POST /api/auth/mobile/login issues a 7-day bearer token.

Spec: docs/superpowers/specs/2026-12-11-android-mobile-login-design.md
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_mobile_login.sqlite")

import unittest  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.main as main_mod  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.roles import Role  # noqa: E402
from app.core.security import decode_token  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models.supplier import SupplierMaster  # noqa: E402
from app.services import company_service, user_service  # noqa: E402

SEVEN_DAYS = 7 * 24 * 60 * 60
PASSWORD = "secret123"


class MobileLoginTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
        )
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)()
        company_service.seed_companies(self.db)
        user_service.create_user(
            self.db, email="manager@example.com", password=PASSWORD, full_name="Manager", role="manager",
        )
        user_service.create_user(
            self.db, email="gone@example.com", password=PASSWORD, full_name="Gone", role="manager",
            is_active=False,
        )
        user_service.create_user(
            self.db, email="desk1@employee.local", password=PASSWORD, full_name="Desk One",
            role=Role.EMPLOYEE, emp_code="E1", username="DESK1",
        )
        supplier = SupplierMaster(supplier_name="SHIVAM ENGINEERS")
        self.db.add(supplier)
        self.db.commit()
        user_service.create_user(
            self.db, email="shivam@supplier.com", password=PASSWORD, full_name="Shivam",
            role=Role.SUPPLIER, supplier_id=supplier.id,
            company_id=company_service.get_by_code(self.db, "102").id, check_email=False,
        )
        main_mod.app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(main_mod.app)

    def tearDown(self):
        main_mod.app.dependency_overrides.clear()
        self.db.close()
        self.engine.dispose()

    def _login(self, path, ident, password=PASSWORD):
        return self.client.post(path, json={**ident, "password": password})

    def _mobile(self, ident):
        r = self._login("/api/auth/mobile/login", ident)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _switch(self, token, company="101"):
        return self.client.post(
            "/api/auth/switch-company", json={"company": company},
            headers={"Authorization": f"Bearer {token}"},
        )

    # --- Task 1: mobile login -------------------------------------------------

    def test_mobile_login_returns_7_day_token(self):
        body = self._mobile({"email": "manager@example.com"})
        self.assertEqual(body["expires_in"], SEVEN_DAYS)
        claims = decode_token(body["access_token"])
        self.assertEqual(claims["client"], "mobile")
        self.assertAlmostEqual(claims["exp"] - claims["iat"], SEVEN_DAYS, delta=60)
        self.assertEqual(body["user"]["email"], "manager@example.com")

    def test_mobile_login_wrong_password_401(self):
        r = self._login("/api/auth/mobile/login", {"email": "manager@example.com"}, password="nope")
        self.assertEqual(r.status_code, 401, r.text)

    def test_mobile_login_inactive_user_401(self):
        r = self._login("/api/auth/mobile/login", {"email": "gone@example.com"})
        self.assertEqual(r.status_code, 401, r.text)

    def test_mobile_login_by_username(self):
        body = self._mobile({"username": "DESK1"})
        self.assertEqual(decode_token(body["access_token"])["client"], "mobile")

    def test_mobile_token_works_on_me(self):
        token = self._mobile({"email": "manager@example.com"})["access_token"]
        r = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["email"], "manager@example.com")

    def test_mobile_login_keeps_company_claim(self):
        body = self._mobile({"email": "manager@example.com", "company": "101"})
        claims = decode_token(body["access_token"])
        self.assertEqual(claims["company"], "101")
        self.assertEqual(claims["client"], "mobile")

    def test_web_login_unchanged(self):
        r = self._login("/api/auth/login", {"email": "manager@example.com"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["expires_in"], settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
        self.assertNotIn("client", decode_token(r.json()["access_token"]))

    # --- Task 2: switch-company keeps the mobile lifetime ---------------------

    def test_switch_company_keeps_mobile_lifetime(self):
        token = self._mobile({"email": "manager@example.com"})["access_token"]
        r = self._switch(token)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["expires_in"], SEVEN_DAYS)
        claims = decode_token(r.json()["access_token"])
        self.assertEqual(claims["client"], "mobile")
        self.assertEqual(claims["company"], "101")
        self.assertAlmostEqual(claims["exp"] - claims["iat"], SEVEN_DAYS, delta=60)

    def test_switch_company_web_token_stays_short(self):
        r = self._login("/api/auth/login", {"email": "manager@example.com"})
        r = self._switch(r.json()["access_token"])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["expires_in"], settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
        self.assertNotIn("client", decode_token(r.json()["access_token"]))

    def test_switch_company_supplier_mobile_token_403(self):
        token = self._mobile({"email": "shivam@supplier.com"})["access_token"]
        self.assertEqual(self._switch(token).status_code, 403)


if __name__ == "__main__":
    unittest.main()
