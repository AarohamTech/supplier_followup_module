"""The "account" role behaves exactly like "user": same rank, same guards,
same pages. It is a staff role (never an employee-portal or supplier login)."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_me_tasks.sqlite")

import unittest  # noqa: E402

from app.core import roles  # noqa: E402
from app.core.account_kind import is_employee_account, is_staff_account  # noqa: E402
from app.core.roles import Role  # noqa: E402
from app.schemas.user import UserCreate  # noqa: E402
from app.services import user_service  # noqa: E402
from tests import test_me_tasks as base  # noqa: E402

PASSWORD = base.PASSWORD


class AccountRoleUnitTests(unittest.TestCase):
    def test_same_rank_as_user(self):
        self.assertEqual(roles.rank(Role.ACCOUNT), roles.rank(Role.USER))
        for minimum in roles.ALL_ROLES + (Role.SUPPLIER, Role.EMPLOYEE):
            self.assertEqual(roles.role_at_least(Role.ACCOUNT, minimum),
                             roles.role_at_least(Role.USER, minimum), minimum)
            self.assertEqual(roles.role_at_least(minimum, Role.ACCOUNT),
                             roles.role_at_least(minimum, Role.USER), minimum)

    def test_other_ranks_unchanged(self):
        self.assertEqual([roles.rank(r) for r in ("viewer", "user", "manager", "admin")], [1, 2, 3, 4])
        self.assertEqual(roles.rank("supplier"), 0)
        self.assertEqual(roles.rank("employee"), 0)

    def test_known_and_listed(self):
        self.assertIn("account", roles.ALL_ROLES)
        self.assertEqual(roles.normalize_role(" Account "), "account")
        self.assertEqual(UserCreate(email="a@corp.com", password="x" * 8, role="account").role, "account")

    def test_staff_not_employee_even_with_desk_code(self):
        class U:
            supplier_id = None
            emp_code = "E9"
            role = "account"
        self.assertFalse(is_employee_account(U()))
        self.assertTrue(is_staff_account(U()))


class AccountRoleApiTests(unittest.TestCase):
    setUp = base.MeTasksTests.setUp
    tearDown = base.MeTasksTests.tearDown

    def _status(self, method, path, email, **kw):
        r = self.client.post("/api/auth/mobile/login", json={"password": PASSWORD, "email": email})
        self.assertEqual(r.status_code, 200, r.text)
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return self.client.request(method, path, headers=h, **kw).status_code

    def test_same_answers_as_user(self):
        user_service.create_user(self.db, email="acc@example.com", password=PASSWORD,
                                 full_name="Acc", role="account")
        checks = [
            ("GET", "/api/me/workload", {}),                 # any staff
            ("GET", "/api/reports/workload", {}),            # user+
            ("GET", "/api/settings/scheduler", {}),          # read for all staff
            ("PUT", "/api/settings/mail-window", {"json": {}}),  # manager only
            ("GET", "/api/users", {}),                       # admin only
        ]
        for method, path, kw in checks:
            as_user = self._status(method, path, "alice@example.com", **kw)
            as_account = self._status(method, path, "acc@example.com", **kw)
            self.assertEqual(as_account, as_user, f"{method} {path}")
        self.assertEqual(self._status("GET", "/api/reports/workload", "acc@example.com"), 200)
        self.assertEqual(self._status("GET", "/api/users", "acc@example.com"), 403)
        self.assertEqual(self._status("PUT", "/api/settings/mail-window", "acc@example.com", json={}), 403)
