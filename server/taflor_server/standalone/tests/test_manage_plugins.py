"""The plugin screens of the management UI (M2-10, SPEC §10.5, §10.7, §11.1), per role and per
source: who opens which screen, the install job and its polling, the review with every field,
the trust checkbox for code, sources the policy leaves out, the catalogue browser, update,
rollback, "disable everywhere" and uninstall."""

import json
import os
import re
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from taflor_server.installs import jobs, services
from taflor_server.installs.storage import plugins_root
from taflor_server.installs.tests.archives import plugin, zipped
from taflor_server.models import AuditEntry, PluginInstallJob, PluginRecord
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld
from taflor_server.standalone.tests.test_manage import StrictPolicyMixin
from taflor_server.tests.test_installs_services import (
    CATALOG,
    ServiceTestCase,
    module,
    standalone,
)
from taflor_server.tests.utils import add_extension

PLUGINS = reverse("manage:plugins")
INSTALL = reverse("manage:plugin_install")
CATALOGUE = reverse("manage:plugin_catalogue")


def upload(files, name="p.zip"):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(name, zipped(files), content_type="application/zip")


@override_settings(TABLE_HOST=HOST, TABLE_INSTALL_JOBS_INLINE=True)
class ScreenTestCase(StrictPolicyMixin, StandaloneWorld, ServiceTestCase):
    """The standalone world (an admin, a GM of ``game``, players, a stranger), the services'
    test setup (a data folder, ``FakeLocks``, canned network answers) and inline jobs."""

    def post_zip(self, files, game=None, expect=302):
        data = {"source_type": "zip", "zip-archive": upload(files)}
        if game is not None:
            data["zip-game"] = game.pk
        response = self.client.post(INSTALL, data)
        self.assertEqual(response.status_code, expect, response.content[:2000])
        return response

    def job(self):
        return PluginInstallJob.objects.order_by("-created_at").first()

    def commit(self, job, **fields):
        return self.client.post(
            reverse("manage:plugin_job_commit", args=[job.pk]),
            {name: "on" for name, on in fields.items() if on},
        )

    def install(self, files, **fields):
        """Install ``files`` as the logged-in user, through the screens."""
        self.post_zip(files)
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.commit(job, **fields)
        self.assertEqual(response.status_code, 200, response.content[:2000])
        return job


class AccessTests(ScreenTestCase):
    def test_anonymous_visitors_log_in_first(self):
        for url in (PLUGINS, INSTALL, CATALOGUE):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith("/accounts/login/"))

    def test_players_and_strangers_are_refused(self):
        for user in (self.player, self.viewer, self.stranger):
            self.log_in(user)
            for url in (PLUGINS, INSTALL, CATALOGUE):
                with self.subTest(user=user.username, url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403)
                    self.assert_strict(response)

    def test_an_admin_opens_every_screen_with_the_strict_policy(self):
        self.log_in(self.admin)
        for url in (PLUGINS, INSTALL):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assert_strict(response)
                self.assertNotIn(b"<script>", response.content)
                self.assertNotIn(b"style=", response.content)

    def test_a_gm_reads_but_changes_nothing_instance_wide(self):
        self.log_in(self.admin)
        self.install(plugin({"a.json": {}}))
        self.log_in(self.gm)
        self.assertEqual(self.client.get(PLUGINS).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("manage:plugin", args=["moss"])).status_code, 200
        )
        for name in (
            "plugin_move_games",
            "plugin_disable_everywhere",
            "plugin_check_update",
            "plugin_remove",
        ):
            with self.subTest(name=name):
                response = self.client.post(
                    reverse(f"manage:{name}", args=["moss"]), {"version": "1.0.0"}
                )
                self.assertEqual(response.status_code, 403)
        self.assertTrue(PluginRecord.objects.filter(plugin_id="moss").exists())

    def test_the_navigation_names_the_plugin_screens(self):
        self.log_in(self.gm)
        response = self.client.get(reverse("manage:audit"))
        self.assertContains(response, f'href="{PLUGINS}"')
        # The install screen opens from the plugin list, as a dialog or (without its
        # script) as a page.
        self.assertNotContains(response, f'href="{INSTALL}"')

    def test_the_plugin_list_opens_the_install_dialog(self):
        self.log_in(self.admin)
        with override_settings(TABLE_PLUGINS=standalone(catalogs=[CATALOG])):
            response = self.client.get(PLUGINS)
        self.assertContains(
            response,
            f'<a class="ui-button" href="{INSTALL}" data-ui-open="install-dialog">',
        )
        self.assertContains(response, '<dialog class="ui-dialog manage-install-dialog"')
        for source in ("folder", "zip", "github", "manifest_url"):
            self.assertContains(response, f'name="source_type" value="{source}"')
        # A closed dialog asks the catalogues nothing: their list loads when it shows.
        self.assertContains(response, 'hx-trigger="intersect once"')
        self.assertNotContains(response, 'hx-trigger="load"')

    def test_a_job_belongs_to_whoever_started_it(self):
        self.log_in(self.admin)
        self.post_zip(plugin({"a.json": {}}))
        job = self.job()
        self.log_in(self.gm)
        for name in ("plugin_job", "plugin_job_status"):
            response = self.client.get(reverse(f"manage:{name}", args=[job.pk]))
            self.assertEqual(response.status_code, 404)
        response = self.client.post(reverse("manage:plugin_job_commit", args=[job.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(PluginRecord.objects.exists())


class InstallAndReviewTests(ScreenTestCase):
    def setUp(self):
        super().setUp()
        self.log_in(self.admin)

    def test_a_zip_install_runs_as_a_job_and_shows_the_review(self):
        files = plugin(
            {"a.json": {}},
            api="^1.0",
            requires=[{"id": "dice", "version": "^1.0"}],
            contributes={"tokenFrames": ["moss-green"]},
        )
        response = self.post_zip(files)
        job = self.job()
        self.assertRedirects(response, reverse("manage:plugin_job", args=[job.pk]))
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertNotIn("upload", job.source)
        page = self.client.get(response["Location"])
        self.assert_strict(page)
        for text in (
            "Review moss 1.0.0",
            "T0 content",
            "^1.0",
            "dice ^1.0",
            "tokenFrames",
            "moss-green",
            "Permissions",
            "Table capabilities",
            "Extra CSP origins",
            "zip upload",
            job.staged["sha256"],
            "not verified",
            "Size",
        ):
            self.assertContains(page, text)
        self.assertNotContains(page, 'name="trust_code"')
        self.assertFalse(PluginRecord.objects.exists())
        with self.captureOnCommitCallbacks(execute=True):
            done = self.commit(job)
        self.assertContains(done, "moss 1.0.0 is installed.")
        record = PluginRecord.objects.get()
        self.assertEqual((record.plugin_id, record.installed_by), ("moss", self.admin))
        self.assertEqual(
            AuditEntry.objects.get(action="plugin.install").target, "moss@1.0.0"
        )
        job.refresh_from_db()
        self.assertEqual(job.status, PluginInstallJob.COMMITTED)
        listing = self.client.get(PLUGINS)
        self.assertContains(listing, "Moss")
        self.assertContains(listing, record.sha256[:10])

    def test_a_systems_review_shows_its_types_sheets_and_dice(self):
        schema = {"type": "object", "properties": {"hp": {"type": "integer"}}}
        files = plugin(
            {"schemas/hero.json": schema, "frames/sheet.html": "<!doctype html>"},
            id="saga",
            kind="system",
            api="^1.0",
            frames="frames/",
            types={
                "actor": {
                    "hero": {
                        "schema": "schemas/hero.json",
                        "schemaVersion": 2,
                        "playerCreatable": True,
                        "token": {"health": {"value": "/hp", "max": "/hp"}},
                    }
                }
            },
            migrations=[{"type": "actor", "subtype": "hero", "to": 2, "steps": []}],
            sheets=[{"kind": "actor", "url": "frames/sheet.html?ref={ref}"}],
            dice={
                "rolls": {"act": {"expression": "2d6"}},
                "classes": [{"name": "miss", "total": {"max": 6}}],
            },
        )
        self.post_zip(files)
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assert_strict(page)
        for text in (
            "Document types",
            "actor/hero",
            "schema version 2",
            "players create them",
            "can be tokens",
            "frames/sheet.html?ref={ref}",
            "2d6",
            "miss",
        ):
            self.assertContains(page, text)
        self.assertNotContains(page, "Contributes")

    def test_a_module_needs_the_trust_checkbox(self):
        files = module(
            permissions=[{"name": "sound", "reason": "bells"}],
            csp={"connect-src": ["https://weather.example"]},
        )
        self.post_zip(files)
        job = self.job()
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, 'name="trust_code"')
        self.assertContains(page, "T3 code")
        self.assertContains(page, "1 module")
        self.assertContains(page, "bells")
        self.assertContains(page, "connect-src")
        self.assertContains(page, "https://weather.example")
        refused = self.commit(job)
        self.assertEqual(refused.status_code, 400)
        self.assertFalse(PluginRecord.objects.exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.commit(job, trust_code=True).status_code, 200)
        self.assertEqual(PluginRecord.objects.get().tier, "module")

    def test_an_update_shows_the_diff_and_asks_again(self):
        self.install(
            module("1.0.0", permissions=[{"name": "sound", "reason": "bells"}]),
            trust_code=True,
        )
        self.post_zip(
            module(
                "1.1.0",
                permissions=[
                    {"name": "sound", "reason": "bells"},
                    {"name": "network", "reason": "weather"},
                ],
            )
        )
        job = self.job()
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, "What changed since 1.0.0")
        self.assertContains(page, "New permissions")
        self.assertContains(page, "<code>network</code>", html=True)
        self.assertContains(page, 'name="accept_growth"')
        self.assertContains(page, 'name="all_games"')
        self.assertEqual(self.commit(job, trust_code=True).status_code, 400)
        self.locks.pins[self.game.pk] = {"lantern": "1.0.0"}
        with self.captureOnCommitCallbacks(execute=True):
            done = self.commit(job, trust_code=True, accept_growth=True, all_games=True)
        self.assertContains(done, "Moved to it:")
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.1.0")

    def test_a_failed_validation_lists_its_lines(self):
        self.post_zip({"table-plugin.json": b"{}"})
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.FAILED)
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertTrue(job.errors)
        for text in (job.message, *job.errors):
            self.assertContains(page, escape(text))

    def test_discard_removes_the_staged_files(self):
        self.post_zip(plugin({"a.json": {}}))
        job = self.job()
        staged = jobs_staged_path(job)
        self.assertTrue(staged.is_dir())
        response = self.client.post(reverse("manage:plugin_job_discard", args=[job.pk]))
        self.assertRedirects(response, INSTALL)
        self.assertFalse(staged.exists())
        job.refresh_from_db()
        self.assertEqual(job.status, PluginInstallJob.DISCARDED)

    def test_a_policy_change_before_the_commit_refuses_it(self):
        self.post_zip(plugin({"a.json": {}}))
        job = self.job()
        with override_settings(
            TABLE_PLUGINS=standalone(sources=["bundled", "catalog"])
        ):
            response = self.commit(job)
        self.assertEqual(response.status_code, 400)
        self.assertContains(
            response, "doesn&#x27;t install plugins from zip", status_code=400
        )
        self.assertFalse(PluginRecord.objects.exists())
        job.refresh_from_db()
        self.assertEqual(job.status, PluginInstallJob.DISCARDED)

    def test_the_commit_locks_the_jobs_row(self):
        self.post_zip(plugin({"a.json": {}}))
        job = self.job()
        table = PluginInstallJob._meta.db_table
        with (
            CaptureQueriesContext(connection) as queries,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(self.commit(job).status_code, 200)
        self.assertTrue(
            any(
                table in query["sql"] and "FOR UPDATE" in query["sql"]
                for query in queries.captured_queries
            )
        )

    def test_a_second_submit_of_the_review_keeps_the_job_committed(self):
        from taflor_server.manage.plugins import views

        self.install(plugin({"a.json": {}}))
        job = self.job()
        # The second submit read the job while it was still staged, before the first
        # committed it: under the row's lock it finds the job committed and changes nothing.
        stale = PluginInstallJob.objects.get(pk=job.pk)
        stale.status = PluginInstallJob.STAGED
        with mock.patch.object(views, "_job", return_value=stale):
            response = self.commit(stale)
        self.assertRedirects(
            response,
            reverse("manage:plugin_job", args=[job.pk]),
            fetch_redirect_response=False,
        )
        job.refresh_from_db()
        self.assertEqual(job.status, PluginInstallJob.COMMITTED)
        self.assertEqual(PluginRecord.objects.filter(plugin_id="moss").count(), 1)
        self.assertEqual(AuditEntry.objects.filter(action="plugin.install").count(), 1)
        self.assertIsNone(jobs.commit(job.pk, actor=self.admin))
        jobs.discard(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.status, PluginInstallJob.COMMITTED)


def jobs_staged_path(job):
    from pathlib import Path

    return Path(job.staged["path"])


class PollingTests(ScreenTestCase):
    def setUp(self):
        super().setUp()
        self.log_in(self.admin)

    def test_a_running_job_polls_and_an_ended_one_reloads(self):
        job = PluginInstallJob.objects.create(
            actor=self.admin, source={"type": "zip"}, status=PluginInstallJob.RUNNING
        )
        status = reverse("manage:plugin_job_status", args=[job.pk])
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, f'hx-get="{status}"')
        self.assertContains(page, 'hx-trigger="every 2s"')
        part = self.client.get(status, headers={"HX-Request": "true"})
        self.assertNotIn("HX-Refresh", part)
        self.assertNotContains(part, "<html")
        job.status = PluginInstallJob.FAILED
        job.message = "The download failed."
        job.save()
        part = self.client.get(status, headers={"HX-Request": "true"})
        self.assertEqual(part["HX-Refresh"], "true")
        self.assertNotContains(part, "hx-get")

    def test_a_job_whose_process_is_gone_says_so(self):
        job = PluginInstallJob.objects.create(
            actor=self.admin, source={"type": "zip"}, status=PluginInstallJob.RUNNING
        )
        PluginInstallJob.objects.filter(pk=job.pk).update(
            updated_at=job.updated_at - jobs_stale_after()
        )
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, "the server restarted")
        self.assertNotContains(page, "hx-get")

    def test_a_job_started_outside_tests_runs_in_a_thread_after_the_commit(self):
        from taflor_server.installs import jobs

        with (
            override_settings(TABLE_INSTALL_JOBS_INLINE=False),
            mock.patch.object(jobs.threading, "Thread") as thread,
            self.captureOnCommitCallbacks(execute=False) as callbacks,
        ):
            job = jobs.start({"type": "zip", "upload": b"x"}, actor=self.admin)
        thread.assert_not_called()
        self.assertEqual(len(callbacks), 1)
        with mock.patch.object(jobs.threading, "Thread") as thread:
            callbacks[0]()
        thread.assert_called_once()
        self.assertEqual(thread.call_args.kwargs["args"][0], job.pk)


class JobCleanupTests(ScreenTestCase):
    """What ``jobs.discard_abandoned`` cleans up when the next job starts."""

    def setUp(self):
        super().setUp()
        self.log_in(self.admin)

    def age(self, job, by):
        PluginInstallJob.objects.filter(pk=job.pk).update(
            updated_at=job.updated_at - by
        )

    def next_job(self):
        self.post_zip(plugin({"b.json": {}}, id="fern"))

    def test_jobs_whose_process_is_gone_end_as_failed(self):
        dead = PluginInstallJob.objects.create(
            actor=self.admin, source={"type": "zip"}, status=PluginInstallJob.RUNNING
        )
        self.age(dead, jobs_stale_after())
        running = PluginInstallJob.objects.create(
            actor=self.admin, source={"type": "zip"}, status=PluginInstallJob.RUNNING
        )
        self.next_job()
        dead.refresh_from_db()
        running.refresh_from_db()
        self.assertEqual((dead.status, dead.message), (PluginInstallJob.FAILED, ""))
        self.assertEqual(running.status, PluginInstallJob.RUNNING)
        page = self.client.get(reverse("manage:plugin_job", args=[dead.pk]))
        self.assertContains(page, "the server restarted")
        self.assertNotContains(page, "hx-get")

    def test_unreviewed_plugins_and_left_over_staging_folders_go(self):
        self.post_zip(plugin({"a.json": {}}))
        abandoned = self.job()
        self.age(abandoned, jobs.KEEP_STAGED + timedelta(hours=1))
        self.post_zip(plugin({"a.json": {}}, version="1.1.0"))
        waiting = self.job()
        staging_dir = plugins_root() / ".staging"
        day_old = (timezone.now() - jobs.KEEP_STAGED - timedelta(hours=1)).timestamp()
        # A staged plugin under review keeps its folder however old the folder is.
        held = jobs_staged_path(waiting)
        os.utime(held, (day_old, day_old))
        # A job that died while it staged left a read-only folder nobody holds.
        dead = staging_dir / "moss@2.0.0-dead"
        (dead / "sub").mkdir(parents=True)
        (dead / "sub" / "a.json").write_text("{}")
        os.chmod(dead / "sub" / "a.json", 0o444)
        os.chmod(dead / "sub", 0o555)
        os.utime(dead, (day_old, day_old))
        # One that is staging right now is young.
        young = staging_dir / "moss@3.0.0-young"
        young.mkdir()
        self.next_job()
        abandoned.refresh_from_db()
        self.assertEqual(abandoned.status, PluginInstallJob.DISCARDED)
        self.assertFalse(jobs_staged_path(abandoned).exists())
        self.assertFalse(dead.exists())
        self.assertTrue(held.is_dir())
        self.assertTrue(young.is_dir())
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, PluginInstallJob.STAGED)


class JobLanguageTests(ScreenTestCase):
    def test_the_thread_takes_the_requests_language(self):
        from django.utils import translation

        from taflor_server.installs import jobs

        seen = []
        with (
            override_settings(TABLE_INSTALL_JOBS_INLINE=False),
            mock.patch.object(jobs.threading, "Thread") as thread,
            self.captureOnCommitCallbacks(execute=True),
            translation.override("de"),
        ):
            jobs.start({"type": "zip", "upload": b"x"}, actor=self.admin)
        args = thread.call_args.kwargs["args"]
        with mock.patch.object(
            jobs, "run", side_effect=lambda *a: seen.append(translation.get_language())
        ):
            jobs._run_in_thread(*args)
        self.assertEqual(seen, ["de"])


def jobs_stale_after():
    from datetime import timedelta

    from taflor_server.installs import jobs

    return jobs.STALE_AFTER + timedelta(minutes=1)


class SourceTests(ScreenTestCase):
    """Each source the policy allows has its form, and only those."""

    def forms(self, response):
        return {
            source
            for source in ("folder", "zip", "github", "manifest_url")
            if f'name="source_type" value="{source}"' in response.content.decode()
        }

    def test_an_admin_sees_every_source_of_the_standalone_policy(self):
        self.log_in(self.admin)
        with override_settings(TABLE_PLUGINS=standalone(catalogs=[CATALOG])):
            response = self.client.get(INSTALL)
        self.assertEqual(
            self.forms(response), {"folder", "zip", "github", "manifest_url"}
        )
        self.assertContains(response, 'id="catalogue-results"')
        # The catalogues are no tab among the other sources.
        self.assertNotContains(response, 'id="install-tab-catalog"')

    def test_no_catalogue_browser_without_a_catalogue(self):
        self.log_in(self.admin)
        response = self.client.get(INSTALL)
        self.assertNotContains(response, 'id="catalogue-results"')
        self.assertContains(
            response, "The operator named no catalogue (plugins.catalogs)."
        )
        self.assertEqual(
            self.forms(response), {"folder", "zip", "github", "manifest_url"}
        )

    def test_a_policy_without_a_source_hides_it_and_refuses_it(self):
        self.log_in(self.admin)
        with override_settings(TABLE_PLUGINS=standalone(sources=["bundled", "github"])):
            response = self.client.get(INSTALL)
            self.assertEqual(self.forms(response), {"github"})
            self.assertNotContains(response, 'id="catalogue-results"')
            self.assertContains(
                response,
                "The operator switched off installs from catalogues (plugins.sources).",
            )
            self.assertContains(response, "The other sources below still work.")
            refused = self.client.post(
                INSTALL,
                {"source_type": "zip", "zip-archive": upload(plugin({"a.json": {}}))},
            )
        self.assertEqual(refused.status_code, 403)
        self.assertFalse(PluginInstallJob.objects.exists())

    def test_a_folder(self):
        folder = self.data_dir / "src" / "moss"
        folder.mkdir(parents=True)
        for path, content in plugin({"a.json": {}}).items():
            (folder / path).write_bytes(content)
        self.log_in(self.admin)
        self.client.post(INSTALL, {"source_type": "folder", "folder-path": str(folder)})
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertEqual(job.source, {"type": "folder", "path": str(folder)})

    def test_a_relative_folder_is_a_form_error(self):
        self.log_in(self.admin)
        response = self.client.post(
            INSTALL, {"source_type": "folder", "folder-path": "moss"}
        )
        self.assertContains(response, "absolute path", status_code=400)
        self.assertFalse(PluginInstallJob.objects.exists())

    def test_a_manifest_url_is_verified(self):
        url, sha = self.network.publish(plugin({"a.json": {}}), "1.0.0")
        self.log_in(self.admin)
        self.client.post(
            INSTALL, {"source_type": "manifest_url", "manifest_url-url": url}
        )
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, "manifest URL")
        self.assertContains(page, sha)
        self.assertContains(page, "manage-status--ok")

    def test_github_and_a_failed_fetch(self):
        self.log_in(self.admin)
        self.client.post(
            INSTALL, {"source_type": "github", "github-repo": "owner/moss@v1.0.0"}
        )
        job = self.job()
        self.assertEqual(
            job.source, {"type": "github", "repo": "owner/moss", "tag": "v1.0.0"}
        )
        self.assertEqual(job.status, PluginInstallJob.FAILED)
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, "Try another source")

    def test_a_bad_github_spec_is_a_form_error(self):
        self.log_in(self.admin)
        response = self.client.post(
            INSTALL, {"source_type": "github", "github-repo": "not a repo"}
        )
        self.assertContains(response, "owner/repo", status_code=400)

    def test_the_catalogue(self):
        url, sha = self.network.publish(plugin({"a.json": {}}), "1.0.0")
        self.network.catalogue(
            "moss",
            [
                {
                    "version": "1.0.0",
                    "manifest": url,
                    "sha256": sha,
                    "api": "^1.0",
                    "tier": "content",
                }
            ],
        )
        self.log_in(self.admin)
        with override_settings(TABLE_PLUGINS=standalone(catalogs=[CATALOG])):
            self.client.post(
                INSTALL,
                {
                    "source_type": "catalog",
                    "catalog-catalog": CATALOG,
                    "catalog-plugin": "moss",
                    "catalog-version": "1.0.0",
                },
            )
            job = self.job()
            self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
            with self.captureOnCommitCallbacks(execute=True):
                self.commit(job)
        record = PluginRecord.objects.get()
        self.assertTrue(record.verified)
        self.assertEqual(record.source["type"], "catalog")


class CatalogueBrowserTests(ScreenTestCase):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()
        index = [
            {
                "id": "moss",
                "title": {"en": "Moss", "de": "Moos"},
                "description": {"en": "Green ground."},
                "kind": "content",
                "versions": [
                    {
                        "version": "1.0.0",
                        "manifest": "https://x.example/m1",
                        "sha256": "a" * 64,
                        "api": "^1.0",
                        "tier": "content",
                    },
                    {
                        "version": "1.2.0",
                        "manifest": "https://x.example/m2",
                        "sha256": "b" * 64,
                        "api": "^1.0",
                        "tier": "content",
                        "verifiedWith": "1.0.0",
                    },
                ],
            },
            {
                "id": "lantern",
                "title": {"en": "Lantern"},
                "kind": "client",
                "versions": [
                    {
                        "version": "2.0.0",
                        "manifest": "https://x.example/l",
                        "sha256": "c" * 64,
                        "api": "^9.0",
                        "tier": "module",
                    },
                ],
            },
        ]
        self.network.answers[CATALOG] = json.dumps({"plugins": index}).encode()
        self.enterContext(
            override_settings(TABLE_PLUGINS=standalone(catalogs=[CATALOG]))
        )

    def test_the_newest_versions_with_their_badges(self):
        self.log_in(self.admin)
        response = self.client.get(CATALOGUE)
        self.assertEqual(response.status_code, 200)
        self.assert_strict(response)
        self.assertContains(response, "Moss")
        self.assertContains(response, "1.2.0")
        self.assertContains(response, "compatible (api ^1.0)")
        self.assertContains(response, "tested with Taflor 1.0.0")
        self.assertContains(response, "not compatible (api ^9.0)")
        # No install button for an incompatible plugin.
        self.assertContains(response, 'name="catalog-plugin"', count=1)

    def test_filters_and_the_htmx_part(self):
        self.log_in(self.admin)
        part = self.client.get(
            CATALOGUE, {"tier": "module"}, headers={"HX-Request": "true"}
        )
        self.assertNotContains(part, "<html")
        self.assertContains(part, "Lantern")
        self.assertNotContains(part, "Moss")
        self.assertNotContains(self.client.get(CATALOGUE, {"q": "lant"}), "Moss")
        self.assertNotContains(
            self.client.get(CATALOGUE, {"kind": "content"}), "Lantern"
        )

    def test_a_gm_sees_what_gm_may_install_allows(self):
        self.log_in(self.gm)
        response = self.client.get(CATALOGUE)
        self.assertContains(response, "Moss")
        # What the GM may not install shows without a button, and says why.
        self.assertContains(response, "Lantern")
        self.assertContains(
            response, "A game takes content and skins only. Ask the instance admin."
        )
        self.assertContains(response, 'name="catalog-plugin"', count=1)
        self.assertContains(response, f'name="catalog-game" value="{self.game.pk}"')
        # A GM's install keeps its review.
        self.assertNotContains(response, 'name="catalog-one_click"')
        self.assertContains(response, "You see the review before it is installed.")

    def test_an_admin_browses_for_one_game(self):
        self.log_in(self.admin)
        response = self.client.get(CATALOGUE, {"game": self.game.key})
        self.assertContains(response, "Moss")
        # Into a game: content and skins only.
        self.assertContains(
            response, "A game takes content and skins only. Ask the instance admin."
        )
        self.assertContains(response, f'name="catalog-game" value="{self.game.pk}"')
        self.assertNotContains(response, 'name="catalog-one_click"')
        self.assertContains(
            response, f'type="hidden" name="game" value="{self.game.key}"'
        )

    def test_a_failing_catalogue_is_named(self):
        self.network.answers.pop(CATALOG)
        self.log_in(self.admin)
        response = self.client.get(CATALOGUE)
        self.assertContains(
            response, f"{CATALOG} can't be read right now, so it offers nothing:"
        )
        self.assertContains(response, f"no answer for {CATALOG}")
        self.assertNotContains(response, "No plugin in the catalogues matches.")

    def test_a_refused_index_is_named_and_the_other_sources_stay(self):
        from taflor_server.installs import catalogues, signing

        self.log_in(self.admin)
        with mock.patch.object(
            catalogues,
            "load",
            side_effect=signing.IndexRefused("The index expired at 2026-12-01."),
        ):
            response = self.client.get(INSTALL)
        self.assertContains(
            response,
            f"Taflor didn't accept the index of {CATALOG}, so it offers nothing "
            "from there: The index expired at 2026-12-01.",
        )
        self.assertContains(response, "The other sources still work.")
        self.assertContains(response, 'name="source_type" value="zip"')

    def test_a_tier_the_operator_leaves_out_shows_why(self):
        self.log_in(self.admin)
        with override_settings(
            TABLE_PLUGINS=standalone(
                catalogs=[CATALOG], allow_tiers=["content", "skin", "iframe"]
            )
        ):
            response = self.client.get(CATALOGUE)
        self.assertContains(response, "Lantern")
        self.assertContains(
            response,
            "The operator allows plugins of these tiers only: T0 content, T1 skin, "
            "T2 frame.",
        )
        self.assertContains(response, 'name="catalog-plugin"', count=1)

    def test_yanked_and_blocked_versions_are_never_offered(self):
        index = json.loads(self.network.answers[CATALOG])
        moss, lantern = index["plugins"]
        moss["versions"][1]["status"] = "yanked"
        moss["versions"][1]["reason"] = "broken"
        lantern["status"] = "blocked"
        lantern["reason"] = "malware"
        self.network.answers[CATALOG] = json.dumps(index).encode()
        self.log_in(self.admin)
        response = self.client.get(CATALOGUE)
        # The newest stable version instead of the yanked one, and nothing of a blocked
        # plugin.
        self.assertContains(response, 'name="catalog-version" value="1.0.0"')
        self.assertNotContains(response, "1.2.0")
        self.assertNotContains(response, "Lantern")

    def test_a_version_another_catalogue_blocks_is_left_out(self):
        from taflor_server.models import CatalogueState

        other = "https://other.example.org/index.json"
        CatalogueState.objects.create(
            url=other,
            statuses=[
                {
                    "kind": "plugin",
                    "id": "moss",
                    "version": "1.2.0",
                    "sha256": "b" * 64,
                    "status": "blocked",
                    "reason": "stolen art",
                    "reason_type": "license",
                }
            ],
        )
        self.log_in(self.admin)
        with override_settings(TABLE_PLUGINS=standalone(catalogs=[CATALOG, other])):
            # The other catalogue is out of reach: what it marked last stays in use.
            response = self.client.get(CATALOGUE)
        self.assertNotContains(response, "Moss")
        self.assertContains(response, "Lantern")


class OneClickTests(ScreenTestCase):
    """The admin's install button on a catalogue card (PI-1): one POST installs the plugin
    for the whole instance, unless it asks for more than its card showed."""

    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()
        self.offer("1.0.0")
        self.enterContext(
            override_settings(TABLE_PLUGINS=standalone(catalogs=[CATALOG]))
        )
        self.log_in(self.admin)

    def offer(self, *versions, tier="content", files=None, title="Moss", **fields):
        entries = []
        for version in versions:
            url, sha = self.network.publish(
                files(version)
                if files
                else plugin({"a.json": {}}, version=version, **fields),
                version,
                base="https://plugins.example.org/moss",
            )
            entries.append(
                {"version": version, "manifest": url, "sha256": sha, "tier": tier}
            )
        self.network.answers[CATALOG] = json.dumps(
            {
                "plugins": [
                    {
                        "id": "moss" if not files else "lantern",
                        "title": {"en": title},
                        "kind": "content",
                        "tier": tier,
                        "versions": entries,
                    }
                ]
            }
        ).encode()
        from django.core.cache import cache

        cache.clear()

    def click(self, plugin_id="moss", version="1.0.0", tier="content", **extra):
        data = {
            "source_type": "catalog",
            "catalog-catalog": CATALOG,
            "catalog-plugin": plugin_id,
            "catalog-version": version,
            "catalog-one_click": "1",
            "catalog-tier": tier,
            **extra,
        }
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(INSTALL, data)
        self.assertEqual(response.status_code, 302, response.content[:2000])
        return response

    def test_the_install_screen_shows_the_registry_first(self):
        response = self.client.get(INSTALL)
        self.assert_strict(response)
        page = response.content.decode()
        # The cards are on the page itself, before the other sources.
        self.assertIn("Moss", page)
        self.assertLess(page.index("Moss"), page.index("Other sources"))
        self.assertLess(page.index("Moss"), page.index('value="zip"'))
        self.assertNotIn('hx-trigger="intersect once"', page)
        self.assertIn('name="catalog-one_click" value="1"', page)
        self.assertIn('name="catalog-tier" value="content"', page)
        # What it gets, as chips, and the catalogue in a small line at the card's foot.
        gets = page[page.index('<ul class="manage-gets">') :]
        gets = gets[: gets.index("</ul>")]
        self.assertEqual(
            re.findall(r"</svg>([^<]+)</li>", gets), ["Data", "Pictures", "No code"]
        )
        self.assertIn('<p class="manage-entry-source">Catalogue: ', page)
        self.assertIn(
            "Install puts a plugin on the whole instance with one click. If it asks for "
            "permissions or needs plugins this instance lacks, you check that first.",
            page,
        )
        # Opening the screen starts nothing.
        self.assertFalse(PluginInstallJob.objects.exists())

    def test_one_click_installs_the_plugin(self):
        response = self.click()
        job = self.job()
        self.assertRedirects(response, reverse("manage:plugin_job", args=[job.pk]))
        self.assertEqual(job.status, PluginInstallJob.COMMITTED, job.message)
        record = PluginRecord.objects.get()
        self.assertEqual(
            (record.plugin_id, record.version, record.game, record.installed_by),
            ("moss", "1.0.0", None, self.admin),
        )
        self.assertTrue(record.verified)
        self.assertEqual(record.source["type"], "catalog")
        self.assertTrue(
            AuditEntry.objects.filter(
                action="plugin.install", target="moss@1.0.0"
            ).exists()
        )
        self.assertTrue((plugins_root() / "moss" / "1.0.0").is_dir())
        page = self.client.get(response["Location"])
        self.assertContains(page, "moss 1.0.0 is installed.")
        self.assertContains(page, reverse("manage:plugin", args=["moss"]))
        self.assertContains(
            self.client.get(PLUGINS), reverse("manage:plugin", args=["moss"])
        )
        # The card says so and offers it no more.
        card = self.client.get(CATALOGUE)
        self.assertContains(card, ">installed</span>")
        self.assertNotContains(card, 'name="catalog-plugin"')

    def test_a_newer_version_is_an_update_with_its_review(self):
        self.click()
        self.offer("1.0.0", "1.1.0")
        card = self.client.get(CATALOGUE)
        self.assertContains(card, "1.0.0 installed")
        self.assertContains(card, "Update to 1.1.0")
        self.assertContains(card, "You see what changed before it is installed.")
        self.assertNotContains(card, 'name="catalog-one_click"')
        # The click of an older card still stops at the review.
        self.click(version="1.1.0")
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertEqual(job.review["held"], "update")
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(
            page,
            "The one-click install stopped here, so you can check the plugin first.",
        )
        self.assertContains(page, 'name="all_games"')
        self.assertEqual(PluginRecord.objects.count(), 1)

    def test_a_plugin_of_another_tier_stops_at_the_review(self):
        # The catalogue lists a code plugin as content.
        self.offer("1.0.0", files=lambda version: module(version), title="Lantern")
        self.click(plugin_id="lantern")
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertEqual(job.review["held"], "tier")
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, "Its tier isn't the one its card showed.")
        self.assertContains(page, 'name="trust_code"')
        self.assertFalse(PluginRecord.objects.exists())

    def test_a_code_plugin_goes_to_the_review(self):
        self.offer("1.0.0", tier="module", files=lambda version: module(version))
        card = self.client.get(CATALOGUE)
        self.assertContains(card, "Code in the table page")
        self.assertContains(card, "Rights of everyone at the table")
        self.assertContains(card, 'class="manage-get manage-get--warn"', count=2)
        self.assertContains(card, "You see the review before it is installed.")
        self.assertNotContains(card, 'name="catalog-one_click"')
        self.click(plugin_id="lantern", tier="module")
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertEqual(job.review["held"], "module")
        self.assertFalse(PluginRecord.objects.exists())

    def test_the_policy_still_decides(self):
        self.offer("1.0.0", tier="module", files=lambda version: module(version))
        with override_settings(
            TABLE_PLUGINS=standalone(catalogs=[CATALOG], allow_tiers=["content"])
        ):
            card = self.client.get(CATALOGUE)
            self.assertContains(
                card, "The operator allows plugins of these tiers only: T0 content."
            )
            self.assertNotContains(card, 'name="catalog-plugin"')
            self.click(plugin_id="lantern", tier="module")
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.FAILED)
        self.assertFalse(PluginRecord.objects.exists())

    def test_one_click_into_a_game_keeps_the_review(self):
        # The cards for a game have no one-click button, and the server doesn't take one.
        self.click(**{"catalog-game": self.game.pk})
        job = self.job()
        self.assertEqual(job.game, self.game)
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertNotIn("held", job.review)
        self.assertFalse(PluginRecord.objects.exists())

    def test_a_missing_requirement_stops_at_the_review(self):
        self.offer("1.0.0", requires=[{"id": "lantern", "version": "^1.0"}])
        self.click()
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertEqual(job.review["held"], "requires")
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(
            page,
            "It requires a plugin this instance lacks, or conflicts with one it has. "
            "The review lists both.",
        )
        self.assertContains(page, "lantern ^1.0")
        self.assertFalse(PluginRecord.objects.exists())

    def test_a_bundled_requirement_installs_with_one_click(self):
        self.offer("1.0.0", requires=[{"id": "dice", "version": "^1.0"}])
        self.click()
        self.assertEqual(
            self.job().status, PluginInstallJob.COMMITTED, self.job().message
        )

    def test_a_gm_keeps_the_review(self):
        self.log_in(self.gm)
        self.click(**{"catalog-game": self.game.pk})
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertNotIn("held", job.review)
        self.assertFalse(PluginRecord.objects.exists())

    def test_a_refused_commit_ends_the_job_as_failed(self):
        with mock.patch.object(
            services,
            "commit",
            side_effect=services.Refused(
                "installed", "moss@1.0.0 is installed already."
            ),
        ):
            self.click()
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.FAILED)
        self.assertEqual(job.message, "moss@1.0.0 is installed already.")
        self.assertFalse(
            (plugins_root() / ".staging").exists()
            and any((plugins_root() / ".staging").iterdir())
        )
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, "moss@1.0.0 is installed already.")

    def test_one_click_needs_a_post(self):
        response = self.client.get(
            INSTALL,
            {
                "source_type": "catalog",
                "catalog-catalog": CATALOG,
                "catalog-plugin": "moss",
                "catalog-version": "1.0.0",
                "catalog-one_click": "1",
                "catalog-tier": "content",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(PluginInstallJob.objects.exists())


class ListedUpdateTests(ScreenTestCase):
    """The plugin list says when a catalogue lists a newer version (TB-3): the catalogue
    browser's "Update to" on the card, from what the last accepted index left, never
    fetched for the list."""

    offer = OneClickTests.offer
    click = OneClickTests.click

    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()
        self.offer("1.0.0")
        self.enterContext(
            override_settings(TABLE_PLUGINS=standalone(catalogs=[CATALOG]))
        )
        self.log_in(self.admin)
        self.click()
        self.offer("1.0.0", "1.1.0")

    def plugins_without_fetching(self):
        """The plugin list, failing the test if it fetches anything."""
        from taflor_server.installs import fetch as net

        refused = AssertionError("the plugin list fetched")
        with (
            mock.patch.object(net, "fetch", side_effect=refused),
            mock.patch.object(net, "fetch_json", side_effect=refused),
        ):
            response = self.client.get(PLUGINS)
        self.assertEqual(response.status_code, 200)
        return response

    def relist(self, **fields):
        """The catalogue again, with ``fields`` on its version 1.1.0, read at once."""
        from django.core.cache import cache

        index = json.loads(self.network.answers[CATALOG])
        for entry in index["plugins"][0]["versions"]:
            if entry["version"] == "1.1.0":
                entry.update(fields)
        self.network.answers[CATALOG] = json.dumps(index).encode()
        cache.clear()
        self.client.get(CATALOGUE)

    def test_the_card_offers_the_update_with_its_review(self):
        # The catalogue browser read the index: the list knows 1.1.0 from then on.
        self.client.get(CATALOGUE)
        response = self.plugins_without_fetching()
        self.assert_strict(response)
        card = response.content.decode()
        card = card[card.index('<li class="ui-card manage-plugin">') :]
        card = card[: card.index("</li>\n  \n</ul>")]
        self.assertIn("Update to 1.1.0", card)
        self.assertIn("You see what changed before it is installed.", card)
        self.assertIn(f'name="catalog-catalog" value="{CATALOG}"', card)
        self.assertIn('name="catalog-plugin" value="moss"', card)
        self.assertIn('name="catalog-version" value="1.1.0"', card)
        self.assertNotIn("catalog-one_click", card)
        self.assertNotIn('name="catalog-game"', card)
        # The button sends what the catalogue's "Update to" sends: the job stops at the
        # review of what changed.
        data = dict(
            re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', card)
        )
        data.pop("csrfmiddlewaretoken", None)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(INSTALL, data)
        self.assertEqual(response.status_code, 302, response.content[:2000])
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, "What changed since 1.0.0")
        self.assertContains(page, 'name="all_games"')
        with self.captureOnCommitCallbacks(execute=True):
            self.commit(job, all_games=True)
        self.assertTrue(PluginRecord.objects.filter(version="1.1.0").exists())
        # Up to date: no button any more.
        self.assertNotContains(self.plugins_without_fetching(), "Update to")

    def test_the_hint_outlives_the_index_cache(self):
        from django.core.cache import cache

        from taflor_server.installs import catalogues

        self.client.get(CATALOGUE)
        cache.delete(catalogues._cache_key(CATALOG))
        self.assertContains(self.plugins_without_fetching(), "Update to 1.1.0")

    def test_nothing_before_the_catalogue_was_read(self):
        self.assertNotContains(self.plugins_without_fetching(), "Update to")

    def test_nothing_when_the_last_read_failed(self):
        from taflor_server.installs import catalogues

        self.client.get(CATALOGUE)
        del self.network.answers[CATALOG]
        self.assertEqual(catalogues.refresh()[0][0], CATALOG)
        self.assertNotContains(self.plugins_without_fetching(), "Update to")

    def test_nothing_that_the_catalogue_browser_wouldnt_offer(self):
        for fields in (
            {"api": "^9.0"},
            {"status": "yanked", "reason": "broken"},
            {"tier": "module"},
        ):
            with self.subTest(**fields):
                self.relist(**fields)
                self.assertNotContains(self.plugins_without_fetching(), "Update to")
        self.relist(api="^1.0", status="stable", tier="content")
        self.assertContains(self.plugins_without_fetching(), "Update to 1.1.0")

    def test_nothing_from_the_official_index_past_its_expiry(self):
        from django.core.cache import cache

        from taflor_server.installs import catalogues
        from taflor_server.models import CatalogueState

        official = catalogues.OFFICIAL_INDEX
        newest = {
            "moss": {
                "version": "1.1.0",
                "sha256": "b" * 64,
                "api": "",
                "tier": "content",
            }
        }
        cache.set(catalogues._newest_key(official), newest, 60)
        state = CatalogueState.objects.create(
            url=official, expires=timezone.now() + timedelta(days=1)
        )
        with override_settings(TABLE_PLUGINS=standalone(catalogs=[official])):
            self.assertEqual(catalogues.newest_listed(), [(official, newest)])
            self.assertContains(self.plugins_without_fetching(), "Update to 1.1.0")
            state.expires = timezone.now() - timedelta(minutes=1)
            state.save()
            self.assertEqual(catalogues.newest_listed(), [])
            self.assertNotContains(self.plugins_without_fetching(), "Update to")

    def test_a_gm_updates_their_games_own_install_only(self):
        self.client.get(CATALOGUE)
        self.log_in(self.gm)
        # The instance's plugin is the admin's to update.
        self.assertNotContains(self.plugins_without_fetching(), "Update to")
        self.post_zip(plugin({"a.json": {}}), game=self.game)
        with self.captureOnCommitCallbacks(execute=True):
            self.commit(self.job())
        response = self.plugins_without_fetching()
        self.assertContains(response, "Only in Nordlicht")
        self.assertContains(response, "Update to 1.1.0", count=1)
        self.assertContains(
            response, f'name="catalog-game" value="{self.game.pk}"', count=1
        )


class HeldTests(ScreenTestCase):
    def test_what_stops_a_one_click_install(self):
        base = {"tier": "content", "permissions": [], "needs": [], "csp": {}}
        for review, tier, reason in (
            (base, "content", ""),
            (base, "skin", "tier"),
            ({**base, "tier": "module"}, "module", "module"),
            ({**base, "permissions": [{"name": "sound"}]}, "content", "asks"),
            ({**base, "needs": ["dice"]}, "content", "asks"),
            ({**base, "csp": {"img-src": ["https://x"]}}, "content", "asks"),
            ({**base, "update_of": "0.9.0"}, "content", "update"),
            (
                {**base, "requires": [{"id": "lantern", "version": ""}]},
                "content",
                "requires",
            ),
            (
                {**base, "conflicts": [{"id": "dice", "version": ""}]},
                "content",
                "requires",
            ),
            ({**base, "yanked": {"reason": "x"}}, "content", "yanked"),
        ):
            with self.subTest(review=review, tier=tier):
                self.assertEqual(jobs.held(review, tier, {"dice": None}), reason)

    def test_requirements_by_version_range(self):
        base = {"tier": "content", "permissions": [], "needs": [], "csp": {}}
        available = {"lantern": ["1.2.0"], "dice": None}
        for field, item, reason in (
            ("requires", {"id": "lantern", "version": "^1.0"}, ""),
            ("requires", {"id": "lantern", "version": "^2.0"}, "requires"),
            ("requires", {"id": "dice", "version": "^9.0"}, ""),
            ("conflicts", {"id": "lantern", "version": "<1.0"}, ""),
            ("conflicts", {"id": "lantern", "version": "^1.0"}, "requires"),
            ("conflicts", {"id": "moss", "version": ""}, ""),
        ):
            with self.subTest(field=field, item=item):
                self.assertEqual(
                    jobs.held({**base, field: [item]}, "content", available), reason
                )

    def test_a_server_extension_it_requires(self):
        # EXT-2: one resolver for the one-click install and the review screen.
        base = {"tier": "content", "permissions": [], "needs": [], "csp": {}}

        def needs(version="^1.0"):
            return {
                **base,
                "requires": [
                    {"id": "glow", "version": version, "type": "server-extension"}
                ],
            }

        # A plugin of the same id is no server extension, and the reverse.
        self.assertEqual(jobs.held(needs(), "content", {"glow": ["1.0.0"]}), "requires")
        add_extension(self, "glow")
        self.assertEqual(jobs.held(needs(), "content", {}), "")
        self.assertEqual(jobs.held(needs("^2.0"), "content", {}), "requires")
        self.assertEqual(
            jobs.held(
                {**base, "requires": [{"id": "glow", "version": "^1.0"}]}, "content", {}
            ),
            "requires",
        )

    def test_what_the_review_says_of_each_requirement(self):
        self.log_in(self.admin)
        add_extension(self, "glow")
        add_extension(self, "spark")
        self.post_zip(
            plugin(
                requires=[
                    {"id": "dice", "version": "^1.0"},
                    {"id": "lantern", "version": "^1.0"},
                    {"id": "glow", "version": "^1.0", "type": "server-extension"},
                    {"id": "spark", "version": "^2.0", "type": "server-extension"},
                    {"id": "pbta", "version": "^1.0", "type": "server-extension"},
                ]
            )
        )
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page.content.decode()))
        for expected in (
            "dice ^1.0 comes with Taflor",
            "lantern ^1.0 missing: not installed",
            "glow ^1.0 (server extension) this server has 1.0.0",
            "spark ^2.0 (server extension) wrong version: this server has 1.0.0",
            "pbta ^1.0 (server extension) missing: not active on this server",
        ):
            self.assertIn(expected, text)


class GmInstallTests(ScreenTestCase):
    def setUp(self):
        super().setUp()
        self.log_in(self.gm)

    def test_a_gm_installs_content_into_their_game(self):
        response = self.client.get(INSTALL)
        self.assertNotContains(response, 'value="folder"')
        self.assertContains(response, 'value="zip"')
        self.assertNotContains(response, "The whole instance")
        self.post_zip(plugin({"a.json": {}}), game=self.game)
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.STAGED, job.message)
        self.assertNotContains(
            self.client.get(reverse("manage:plugin_job", args=[job.pk])),
            'name="all_games"',
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.commit(job)
        record = PluginRecord.objects.get()
        self.assertEqual(record.game, self.game)
        listing = self.client.get(PLUGINS)
        self.assertContains(listing, "Only in Nordlicht")

    def test_the_games_screen_preselects_a_game(self):
        self.log_in(self.admin)
        response = self.client.get(INSTALL, {"game": self.game.key})
        self.assertContains(
            response,
            f'<option value="{self.game.pk}" selected>Nordlicht</option>',
            html=True,
        )
        self.assertNotContains(
            response,
            f'<option value="{self.other_game.pk}" selected>Südwind</option>',
            html=True,
        )
        # A game the user doesn't lead is no choice: a GM's first game stays unselected.
        self.log_in(self.gm)
        response = self.client.get(INSTALL, {"game": self.other_game.key})
        self.assertNotContains(response, "Südwind")
        self.assertNotContains(response, " selected>")

    def test_not_into_another_game_or_the_instance(self):
        self.post_zip(plugin({"a.json": {}}), game=self.other_game, expect=400)
        self.post_zip(plugin({"a.json": {}}), expect=400)
        self.assertFalse(PluginInstallJob.objects.exists())

    def test_a_skin_needs_gm_may_install(self):
        skin = plugin({"a.css": "body{}"}, kind="skin", styles=["a.css"])
        self.post_zip(skin, game=self.game)
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.FAILED)
        self.assertIn("may not install", job.message)

    def test_no_source_without_gm_may_install(self):
        with override_settings(TABLE_PLUGINS=standalone(gm_may_install=[])):
            response = self.client.get(INSTALL)
            self.assertContains(response, "allows no install source")
            self.assertNotContains(self.client.get(PLUGINS), f'href="{INSTALL}" class')
            self.post_zip(plugin({"a.json": {}}), game=self.game, expect=403)

    def test_a_gm_sees_only_their_games_using_a_plugin(self):
        self.log_in(self.admin)
        self.install(plugin({"a.json": {}}))
        self.locks.pins[self.game.pk] = {"moss": "1.0.0"}
        self.locks.pins[self.other_game.pk] = {"moss": "1.0.0"}
        self.assertContains(self.client.get(PLUGINS), "Südwind")
        self.log_in(self.gm)
        listing = self.client.get(PLUGINS)
        self.assertContains(listing, "Nordlicht")
        self.assertNotContains(listing, "Südwind")


class ManageInstalledTests(ScreenTestCase):
    def setUp(self):
        super().setUp()
        self.log_in(self.admin)
        self.install(module("1.0.0"), trust_code=True)
        self.install(module("1.1.0"), trust_code=True)
        self.detail = reverse("manage:plugin", args=["lantern"])

    def test_the_detail_lists_versions_and_games(self):
        self.locks.pins[self.game.pk] = {"lantern": "1.0.0"}
        response = self.client.get(self.detail)
        self.assert_strict(response)
        self.assertContains(response, "1.1.0")
        self.assertContains(response, "Nordlicht")
        self.assertContains(response, "Check for an update")

    def test_pin_one_game_up_and_back(self):
        self.locks.pins[self.game.pk] = {"lantern": "1.0.0"}
        url = reverse("manage:plugin_pin_game", args=["lantern", self.game.key])
        self.assertRedirects(self.client.post(url, {"version": "1.1.0"}), self.detail)
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.1.0")
        self.client.post(url, {"version": "1.0.0"})
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.0.0")
        self.assertEqual(
            list(
                AuditEntry.objects.filter(game=self.game)
                .values_list("action", flat=True)
                .order_by("pk")
            ),
            ["plugin.update", "plugin.rollback"],
        )

    def test_an_update_that_grows_asks_first(self):
        self.install(
            module("1.2.0", permissions=[{"name": "network", "reason": "weather"}]),
            trust_code=True,
            accept_growth=True,
        )
        self.locks.pins[self.game.pk] = {"lantern": "1.1.0"}
        url = reverse("manage:plugin_move_games", args=["lantern"])
        response = self.client.post(url, {"version": "1.2.0"})
        self.assertContains(response, "Confirm the change of version", status_code=409)
        self.assertContains(response, "network", status_code=409)
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.1.0")
        response = self.client.post(url, {"version": "1.2.0", "accept_growth": "on"})
        self.assertContains(response, "Nordlicht")
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.2.0")

    def test_a_rollback_names_what_players_will_see(self):
        policy = {"kind": "token", "key": "depth", "visible_to": "gm"}
        self.install(module("1.2.0", dataPolicies=[policy]), trust_code=True)
        self.locks.pins[self.game.pk] = {"lantern": "1.2.0"}
        url = reverse("manage:plugin_move_games", args=["lantern"])
        response = self.client.post(url, {"version": "1.1.0"})
        self.assertContains(response, "token: depth", status_code=409)
        self.assertContains(response, "So far only the game master", status_code=409)
        self.client.post(url, {"version": "1.1.0", "accept_growth": "on"})
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.1.0")

    def test_disable_everywhere(self):
        self.locks.pins[self.game.pk] = {"lantern": "1.0.0"}
        response = self.client.post(
            reverse("manage:plugin_disable_everywhere", args=["lantern"])
        )
        self.assertContains(response, "Nordlicht")
        self.assertEqual(self.locks.pins[self.game.pk], {})

    def test_uninstall_lists_the_games_first(self):
        self.locks.pins[self.game.pk] = {"lantern": "1.0.0"}
        url = reverse("manage:plugin_remove", args=["lantern"])
        response = self.client.get(url)
        self.assertContains(response, "still use it")
        self.assertContains(response, "Nordlicht")
        refused = self.client.post(url, {"data": "keep"})
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(PluginRecord.objects.count(), 2)

    def test_uninstall_one_version_keeps_the_rest(self):
        url = reverse("manage:plugin_remove", args=["lantern"]) + "?version=1.0.0"
        self.assertContains(self.client.get(url), "Other versions stay installed")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(url, {"version": "1.0.0", "data": "keep"})
        self.assertContains(response, "Removed lantern 1.0.0.")
        self.assertEqual(
            list(PluginRecord.objects.values_list("version", flat=True)), ["1.1.0"]
        )

    def test_uninstall_and_delete_makes_a_backup_first(self):
        url = reverse("manage:plugin_remove", args=["lantern"])
        page = self.client.get(url)
        self.assertContains(page, "Data left behind")
        self.assertContains(page, "the server makes a backup")
        with (
            mock.patch.object(
                HOST_CLASS(),
                "backup",
                return_value="Wrote /data/backups/x.tar (1.0 MB).",
            ) as backup,
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.client.post(url, {"data": "delete"})
        backup.assert_called_once()
        self.assertContains(response, "Its data is deleted.")
        self.assertContains(response, "Wrote /data/backups/x.tar")
        self.assertFalse(PluginRecord.objects.exists())

    def test_a_failed_backup_removes_nothing(self):
        url = reverse("manage:plugin_remove", args=["lantern"])
        with mock.patch.object(
            HOST_CLASS(), "backup", side_effect=RuntimeError("disk full")
        ):
            response = self.client.post(url, {"data": "delete"})
        self.assertContains(response, "disk full", status_code=400)
        self.assertEqual(PluginRecord.objects.count(), 2)

    def test_the_update_check_runs_as_a_job(self):
        response = self.client.post(
            reverse("manage:plugin_check_update", args=["lantern"])
        )
        job = self.job()
        self.assertRedirects(response, reverse("manage:plugin_job", args=[job.pk]))
        # An upload has no update check.
        self.assertEqual(job.status, PluginInstallJob.FAILED)
        self.assertIn("no update check", job.message)

    def test_the_update_check_finds_nothing_newer(self):
        with mock.patch.object(services, "update_source", return_value=(None, None)):
            self.client.post(reverse("manage:plugin_check_update", args=["lantern"]))
        job = self.job()
        self.assertEqual(job.status, PluginInstallJob.CURRENT)
        page = self.client.get(reverse("manage:plugin_job", args=[job.pk]))
        self.assertContains(page, "lantern is up to date.")


def HOST_CLASS():  # noqa: N802 - reads as the class it returns
    from django.utils.module_loading import import_string

    return import_string(HOST)
