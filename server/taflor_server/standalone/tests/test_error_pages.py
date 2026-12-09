"""The standalone host's error pages in the design system (QA-1)."""

from django.template.loader import render_to_string
from django.test import TestCase, override_settings

from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld


@override_settings(TABLE_HOST=HOST)
class ErrorPageTests(StandaloneWorld, TestCase):
    def test_not_found_has_the_shell_and_a_way_home(self):
        self.log_in(self.player)
        response = self.client.get("/no-such-page/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Page not found", status_code=404)
        self.assertContains(response, 'class="ui-topbar"', status_code=404)
        self.assertContains(response, "Your games", status_code=404)

    def test_no_access_says_whom_to_ask(self):
        self.log_in(self.player)
        response = self.client.get("/manage/")
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "No access", status_code=403)

    def test_the_server_error_page_renders_without_a_request(self):
        page = render_to_string("500.html")
        self.assertIn("Something went wrong", page)
        self.assertIn('href="/"', page)
