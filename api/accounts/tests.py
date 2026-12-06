from django.test import TestCase
from rest_framework.test import APIClient

from .models import AccessGroup, User


class ACLTests(TestCase):
    def setUp(self):
        self.group = AccessGroup.objects.create(
            name="Consulta de frota",
            permissions=["assets.view"],
        )
        self.user = User.objects.create_user(
            "acl@example.com",
            "strong-password",
            full_name="Usuário ACL",
            access_group=self.group,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_acl_allows_only_selected_capability(self):
        self.assertTrue(self.user.has_acl("assets.view"))
        self.assertFalse(self.user.has_acl("assets.manage"))
        self.assertEqual(self.client.get("/api/equipment/").status_code, 200)
        self.assertEqual(self.client.post("/api/categories/", {"name": "Bloqueada"}).status_code, 403)

    def test_current_user_exposes_acl(self):
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["access_group_name"], "Consulta de frota")
        self.assertEqual(response.data["permissions"], ["assets.view"])


class BrowserSessionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("operator@example.com", "correct-password", full_name="Operador")
        self.browser = APIClient(enforce_csrf_checks=True)
        self.url = "/api/auth/session/"
        self.credentials = {"email": self.user.email, "password": "correct-password"}

    def test_session_uses_csrf_cookie_and_logout_revokes_access(self):
        anonymous = self.browser.get(self.url)
        self.assertIsNone(anonymous.data["user"])
        self.assertEqual(self.browser.post(self.url, self.credentials, format="json").status_code, 403)
        session = self.browser.post(
            self.url, self.credentials, format="json", HTTP_X_CSRFTOKEN=anonymous.data["csrfToken"]
        )
        self.assertEqual(session.status_code, 200)
        self.assertEqual(session.data["user"]["id"], self.user.pk)
        self.assertTrue(session.cookies["sessionid"]["httponly"])
        self.assertNotIn("access", session.data)
        self.assertIn("no-store", session["Cache-Control"])
        self.assertNotEqual(session.data["csrfToken"], anonymous.data["csrfToken"])
        self.assertEqual(self.browser.get("/api/auth/me/").status_code, 200)
        self.assertEqual(self.browser.delete(self.url).status_code, 403)
        self.assertEqual(self.browser.delete(self.url, HTTP_X_CSRFTOKEN=session.data["csrfToken"]).status_code, 204)
        self.assertEqual(self.browser.get("/api/auth/me/").status_code, 401)

    def test_token_login_remains_available_to_integrations(self):
        response = self.browser.post("/api/auth/login/", self.credentials, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.browser.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        self.assertEqual(self.browser.get("/api/auth/me/").status_code, 200)
