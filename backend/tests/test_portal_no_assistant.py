"""The HI Assistant was removed from the Supplier Portal: suppliers must not be
able to reach any AI assistant endpoint, even by calling the API directly."""
from __future__ import annotations

import os
import unittest

os.environ.setdefault("DATABASE_URL", "sqlite:///./_test_portal_no_assistant.sqlite")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


class SupplierPortalHasNoAssistantTests(unittest.TestCase):
    def test_no_assistant_routes_registered_under_portal(self):
        paths = [getattr(r, "path", "") for r in app.routes]
        portal_ai = [p for p in paths if p.startswith("/api/portal/") and "assistant" in p]
        self.assertEqual(portal_ai, [])

    def test_assistant_urls_return_404(self):
        client = TestClient(app)
        self.assertEqual(client.get("/api/portal/assistant/health").status_code, 404)
        self.assertEqual(
            client.post("/api/portal/assistant/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code,
            404,
        )


if __name__ == "__main__":
    unittest.main()
