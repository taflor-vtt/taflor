"""The standalone host's CSRF failure view (``csrf.csrf_failure``, SPEC §6.9): a JSON request
that fails the CSRF check gets ``{"error", "code": "csrf.failed"}`` (403), every other request
Django's HTML page; a valid token passes."""

import json

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from taflor_server import protocol
from taflor_server.csrf import wants_json
from taflor_server.host import ROLE_GM
from taflor_server.testing.fixtures import make_table
from taflor_server.tests.utils import fresh_host

#: A CSRF secret as Django sets it in the cookie; the header may carry it as is.
TOKEN = "a" * 32


class CsrfFailureTests(TestCase):
    def setUp(self):
        fresh_host()
        fixture = make_table(seats={"gm": ROLE_GM})
        self.table = fixture.table
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(fixture["gm"])
        self.prefs = reverse("table:prefs")

    def post_json(self, url, data, **headers):
        return self.client.post(
            url, json.dumps(data), content_type="application/json", **headers
        )

    def assert_csrf_failed(self, response):
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response["Content-Type"], "application/json")
        body = response.json()
        self.assertEqual(set(body), {"error", "code"})
        self.assertEqual(body["code"], "csrf.failed")
        self.assertIn(body["code"], protocol.ERROR_CODES)
        return body["error"]

    def test_the_standalone_host_uses_it(self):
        self.assertEqual(settings.CSRF_FAILURE_VIEW, "taflor_server.csrf.csrf_failure")

    def test_a_json_write_without_a_token_gets_csrf_failed_in_the_users_language(self):
        text = self.assert_csrf_failed(self.post_json(self.prefs, {"color": "#ff0000"}))
        self.assertIn("Reload the page", text)
        text = self.assert_csrf_failed(
            self.post_json(self.prefs, {"color": "#ff0000"}, HTTP_ACCEPT_LANGUAGE="de")
        )
        self.assertEqual(
            text,
            "Das Sicherheitstoken dieser Seite gilt nicht mehr. "
            "Lade die Seite neu und versuche es dann erneut.",
        )

    def test_a_wrong_token_is_refused_the_same_way(self):
        self.client.cookies["csrftoken"] = TOKEN
        self.assert_csrf_failed(
            self.post_json(self.prefs, {"color": "#ff0000"}, HTTP_X_CSRFTOKEN="b" * 32)
        )

    def test_an_upload_that_accepts_json_and_an_api_path_get_json(self):
        upload = reverse("table:upload", kwargs={"pk": self.table.pk})
        picture = SimpleUploadedFile("a.png", b"\x89PNG", content_type="image/png")
        self.assert_csrf_failed(
            self.client.post(upload, {"file": picture}, HTTP_ACCEPT="application/json")
        )
        library = reverse(
            "table:library_action",
            kwargs={"pk": self.table.pk, "provider": "adventure", "action": "add"},
        )
        self.assert_csrf_failed(self.client.post(library))

    def test_an_html_form_still_gets_djangos_page(self):
        response = self.client.post(
            self.prefs,
            {"color": "#ff0000"},
            HTTP_ACCEPT="text/html,application/xhtml+xml,*/*;q=0.8",
        )
        self.assertEqual(response.status_code, 403)
        self.assertTrue(response["Content-Type"].startswith("text/html"))
        self.assertIn(b"CSRF", response.content)

    def test_a_valid_token_passes(self):
        self.client.cookies["csrftoken"] = TOKEN
        response = self.post_json(
            self.prefs, {"color": "#ff0000"}, HTTP_X_CSRFTOKEN=TOKEN
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["color"], "#ff0000")


class WantsJsonTests(SimpleTestCase):
    def wants(self, path="/1/upload/", **headers):
        return wants_json(RequestFactory().post(path, **headers))

    def test_the_rule(self):
        self.assertTrue(self.wants("/api/v2/tables/1/library/x/add/"))
        self.assertTrue(self.wants("/phasesix/table/api/v2/tables/1/"))
        self.assertTrue(self.wants(CONTENT_TYPE="application/json; charset=utf-8"))
        self.assertTrue(self.wants(HTTP_ACCEPT="application/json"))
        self.assertTrue(self.wants(HTTP_ACCEPT="text/plain, Application/JSON;q=0.9"))
        # Browsers send a wildcard with every form: that is no JSON request.
        self.assertFalse(self.wants(HTTP_ACCEPT="text/html,*/*;q=0.8"))
        self.assertFalse(self.wants(HTTP_ACCEPT="*/*"))
        self.assertFalse(self.wants())
        self.assertFalse(self.wants("/apiary/1/"))
        # q=0 refuses the type (RFC 9110 §12.4.2); a q above 0 or a broken one decides.
        self.assertFalse(self.wants(HTTP_ACCEPT="application/json;q=0"))
        self.assertFalse(
            self.wants(HTTP_ACCEPT="text/html, application/json ; Q=0.000")
        )
        self.assertTrue(self.wants(HTTP_ACCEPT="application/json;q=0.001"))
        self.assertTrue(self.wants(HTTP_ACCEPT="application/json;charset=utf-8;q=1"))
        self.assertFalse(self.wants(HTTP_ACCEPT="application/json;q=nope"))
