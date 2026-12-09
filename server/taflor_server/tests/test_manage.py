"""The core of the management UI (SPEC §11): the audit prune, the plugin error store, the strict
policy and the health checks. The screens per role are tested with the standalone host
(``standalone/tests/test_manage.py``)."""

import io
from datetime import timedelta

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from taflor_server.manage import health, plugin_errors
from taflor_server.manage.csp import manage_policy
from taflor_server.models import AuditEntry
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.test_plugin_messages import REPORT
from taflor_server.tests.utils import create_table_world


class AuditPruneTests(TestCase):
    def row(self, days):
        return AuditEntry.objects.create(
            action="login", at=timezone.now() - timedelta(days=days)
        )

    def prune(self, *args):
        out = io.StringIO()
        call_command("taflor_audit_prune", *args, stdout=out)
        return out.getvalue()

    def test_365_days_by_default(self):
        old, kept = self.row(366), self.row(364)
        self.assertEqual(self.prune(), "Deleted 1 audit rows older than 365 days.\n")
        self.assertEqual(list(AuditEntry.objects.all()), [kept])
        self.assertFalse(AuditEntry.objects.filter(pk=old.pk).exists())
        # Nothing left to delete: a quiet run.
        self.assertEqual(self.prune(), "")

    def test_days(self):
        self.row(40)
        kept = self.row(20)
        self.prune("--days", "30")
        self.assertEqual(list(AuditEntry.objects.all()), [kept])

    def test_more_days_than_the_calendar_has_delete_nothing(self):
        kept = self.row(400)
        for days in ("1000000", "999999999", "1000000000"):
            with self.subTest(days=days):
                self.assertEqual(self.prune("--days", days), "")
        self.assertEqual(list(AuditEntry.objects.all()), [kept])

    def test_days_must_be_positive(self):
        for days in ("0", "-5"):
            with self.subTest(days=days), self.assertRaises(CommandError):
                self.prune("--days", days)


class PluginErrorStoreTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_the_newest_first_and_capped(self):
        for number in range(plugin_errors.KEEP + 5):
            plugin_errors.record(7, {**REPORT, "message": f"error {number}"})
        kept = plugin_errors.recent()
        self.assertEqual(len(kept), plugin_errors.KEEP)
        self.assertEqual(kept[0]["message"], f"error {plugin_errors.KEEP + 4}")
        self.assertEqual(kept[0]["table_id"], 7)
        self.assertEqual(kept[0]["plugin"], "fog-tools")

    def test_long_messages_and_odd_counts(self):
        plugin_errors.record(1, {**REPORT, "message": "x" * 2000, "count": -3})
        (entry,) = plugin_errors.recent()
        self.assertEqual(len(entry["message"]), plugin_errors.MAX_MESSAGE)
        self.assertEqual(entry["count"], 1)


class PluginErrorSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def test_a_report_lands_in_the_store(self):
        socket = self.join(self.player)
        with self.assertLogs("taflor_server.consumers", "WARNING"):
            socket.send_json_to({**REPORT, "count": 2})
            self.assertTrue(socket.receive_nothing())
        (entry,) = plugin_errors.recent()
        self.assertEqual(entry["table_id"], self.table.pk)
        self.assertEqual(
            (entry["plugin"], entry["version"], entry["where"], entry["count"]),
            ("fog-tools", "1.2.0", "render", 2),
        )


class PolicyTests(SimpleTestCase):
    def test_strict(self):
        policy = manage_policy()
        self.assertEqual(policy["script-src"], ["'self'"])
        self.assertEqual(policy["style-src"], ["'self'"])
        self.assertEqual(policy["frame-src"], ["'none'"])
        self.assertEqual(policy["default-src"], ["'none'"])
        self.assertNotIn("'unsafe-inline'", str(policy))
        self.assertNotIn("'unsafe-eval'", str(policy))

    @override_settings(TABLE_STATIC_ORIGIN="https://static.example.org")
    def test_a_static_origin_joins(self):
        policy = manage_policy()
        self.assertEqual(policy["script-src"], ["'self'", "https://static.example.org"])
        self.assertEqual(policy["frame-src"], ["'none'"])


class HealthTests(TestCase):
    def test_the_core_checks_pass_in_a_test(self):
        results = health.run(health.CORE_CHECKS)
        self.assertEqual(
            [r.name for r in results],
            ["database", "migrations", "cache", "channel_layer"],
        )
        for result in results:
            self.assertEqual(result.status, health.OK, result)

    def test_a_check_that_raises_fails(self):
        def broken():
            raise RuntimeError("boom")

        with self.assertLogs("taflor_server.manage.health", "ERROR"):
            (result,) = health.run([broken])
        self.assertEqual((result.name, result.status), ("broken", health.FAIL))

    def test_versions(self):
        import taflor_protocol

        import taflor_server

        versions = health.versions()
        self.assertEqual(versions["taflor"], taflor_server.__version__)
        self.assertEqual(versions["api"], taflor_protocol.API_VERSION)


class PageBaseTests(SimpleTestCase):
    """The core's page base (table/base.html) in the design system's shell keeps its blocks."""

    def test_body_attributes_and_classes(self):
        from django.template import Context, Template

        page = Template(
            '{% extends "table/base.html" %}'
            "{% block ui_body_class %} extra{% endblock %}"
            '{% block body_attributes %} data-page="probe"{% endblock %}'
            "{% block content %}<p>probe</p>{% endblock %}"
        ).render(Context({}))
        self.assertIn('<body class="ui extra" data-page="probe">', page)
        self.assertIn("<p>probe</p>", page)
