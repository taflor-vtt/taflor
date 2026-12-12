"""The cockpit, the home page (UI-1): the game cards, the admin's tabs and status, a game's
cover, "What's new" and the status in the icon bar."""

import io
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from taflor_server.manage import banners, health, status
from taflor_server.models import Game
from taflor_server.standalone import whatsnew
from taflor_server.standalone.games import cockpit
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld

HOME = reverse("games:home")


def cover_url(key):
    return reverse("games:cover", args=[key])


def picture():
    buffer = io.BytesIO()
    Image.new("RGB", (800, 600), (200, 120, 40)).save(buffer, format="PNG")
    return SimpleUploadedFile("cover.png", buffer.getvalue(), content_type="image/png")


class CleanStatusMixin:
    def setUp(self):
        super().setUp()
        cache.delete(status.CHECKS_KEY)
        self.addCleanup(cache.delete, status.CHECKS_KEY)


@override_settings(TABLE_HOST=HOST)
class CardTests(CleanStatusMixin, StandaloneWorld, TestCase):
    def test_a_card_per_game_with_cover_role_and_system(self):
        self.log_in(self.gm)
        response = self.client.get(HOME)
        self.assertContains(response, 'href="/g/nordlicht/"')
        self.assertContains(response, "/static/taflor_ui/img/covers/")
        self.assertContains(response, "Game master")
        self.assertContains(response, "Not played yet")
        self.assertNotContains(response, "/g/suedwind/")

    def test_the_last_played_first(self):
        Game.objects.filter(pk=self.other_game.pk).update(
            played_at=timezone.now() - timedelta(days=2)
        )
        from taflor_server.standalone.models import Membership

        Membership.objects.create(game=self.other_game, user=self.player)
        self.log_in(self.player)
        page = self.client.get(HOME).content.decode()
        self.assertLess(page.index("/g/suedwind/"), page.index("/g/nordlicht/"))
        self.assertIn("Played 2\xa0days ago", page)

    def test_played_under_a_minute_ago(self):
        Game.objects.filter(pk=self.game.pk).update(played_at=timezone.now())
        self.log_in(self.gm)
        response = self.client.get(HOME)
        self.assertContains(response, "Played just now")
        self.assertNotContains(response, "0\xa0minutes")

    def test_whats_new_only_for_admins(self):
        release = SimpleNamespace(
            since="", version="9.9.0", date="", highlights=[], groups=[]
        )
        with mock.patch.object(cockpit, "news", return_value=release):
            self.log_in(self.admin)
            self.assertContains(self.client.get(HOME), "What's new in 9.9.0")
            self.log_in(self.gm)
            self.assertNotContains(self.client.get(HOME), "cockpit-news")

    def test_the_filter(self):
        self.log_in(self.gm)
        response = self.client.get(HOME, {"q": "nord"})
        self.assertContains(response, 'href="/g/nordlicht/"')
        response = self.client.get(HOME, {"q": "zzz"})
        self.assertNotContains(response, 'href="/g/nordlicht/"')
        self.assertContains(response, "No game matches")

    def test_a_player_sees_no_tabs_no_status_and_no_cover_button(self):
        self.log_in(self.player)
        page = self.client.get(HOME).content.decode()
        self.assertNotIn('role="tablist"', page)
        self.assertNotIn("cockpit-status", page)
        self.assertNotIn('data-ui-open="cover-', page)
        self.assertNotIn(reverse("manage:dashboard"), page)

    def test_the_gm_gets_the_cover_button(self):
        self.log_in(self.gm)
        self.assertContains(self.client.get(HOME), 'data-ui-open="cover-nordlicht"')

    def test_an_admin_sees_systems_plugins_and_the_status(self):
        self.log_in(self.admin)
        response = self.client.get(HOME)
        self.assertContains(response, 'role="tablist"')
        self.assertContains(response, 'id="panel-systems"')
        self.assertContains(response, 'id="panel-plugins"')
        self.assertContains(response, reverse("manage:dashboard"))
        self.assertContains(response, "This server")


@override_settings(TABLE_HOST=HOST)
class CoverViewTests(StandaloneWorld, TestCase):
    def setUp(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

    def test_the_gm_chooses_a_default_cover(self):
        self.log_in(self.gm)
        response = self.client.post(cover_url("nordlicht"), {"art": "horror"})
        self.assertRedirects(response, HOME)
        self.assertEqual(Game.objects.get(pk=self.game.pk).cover_art, "horror")

    def test_the_gm_uploads_a_picture(self):
        self.log_in(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(cover_url("nordlicht"), {"picture": picture()})
        self.assertRedirects(response, HOME)
        game = Game.objects.get(pk=self.game.pk)
        self.assertTrue(game.cover.name.endswith(".webp"))
        self.assertContains(self.client.get(HOME), game.cover.url)

    def test_a_broken_picture_is_refused_with_a_message(self):
        self.log_in(self.gm)
        bad = SimpleUploadedFile("cover.png", b"no picture", content_type="image/png")
        response = self.client.post(
            cover_url("nordlicht"), {"picture": bad}, follow=True
        )
        self.assertFalse(Game.objects.get(pk=self.game.pk).cover)
        self.assertContains(response, "ui-toast--error")

    def test_back_to_the_game_page_from_its_dialog(self):
        self.log_in(self.gm)
        game_page = reverse("games:game", args=["nordlicht"])
        response = self.client.post(
            cover_url("nordlicht"), {"art": "sea", "back": "game"}
        )
        self.assertRedirects(response, game_page)
        # Nothing else is a way back: an address given there leads home.
        response = self.client.post(
            cover_url("nordlicht"), {"art": "sea", "back": "https://example.org/"}
        )
        self.assertRedirects(response, HOME)

    def test_nothing_chosen_and_an_unknown_cover(self):
        self.log_in(self.gm)
        for data in ({}, {"art": "unknown"}):
            with self.subTest(data=data):
                response = self.client.post(cover_url("nordlicht"), data, follow=True)
                self.assertContains(response, "ui-toast--error")
        self.assertEqual(Game.objects.get(pk=self.game.pk).cover_art, "")

    def test_only_its_gms(self):
        for user, code in (
            (self.player, 403),
            (self.stranger, 404),
            (self.other_gm, 404),
        ):
            with self.subTest(user=user.username):
                self.log_in(user)
                response = self.client.post(cover_url("nordlicht"), {"art": "sea"})
                self.assertEqual(response.status_code, code)
        self.client.logout()
        self.assertEqual(
            self.client.post(cover_url("nordlicht"), {"art": "sea"}).status_code, 302
        )
        self.assertEqual(Game.objects.get(pk=self.game.pk).cover_art, "")

    def test_post_only(self):
        self.log_in(self.gm)
        self.assertEqual(self.client.get(cover_url("nordlicht")).status_code, 405)


@override_settings(TABLE_HOST=HOST)
class StatusTests(CleanStatusMixin, StandaloneWorld, TestCase):
    def test_failing_checks_and_banners_count(self):
        failing = health.Check("disk", health.FAIL, "1 MB free")
        banners.register("zz-test", lambda request: banners.Banner("Restart required."))
        self.addCleanup(banners.unregister, "zz-test")
        self.log_in(self.admin)
        with mock.patch.object(health, "run", return_value=[failing]):
            response = self.client.get(HOME)
        self.assertContains(response, "Restart required.")
        self.assertContains(response, "1 MB free")
        self.assertContains(response, "2 need a look")
        self.assertContains(response, 'class="ui-iconbtn-count">2<')

    def test_each_blocked_install_counts(self):
        # A banner of blocked installs counts each one (SPEC §10.12), another banner once.
        banners.register(
            "zz-blocked",
            lambda request: banners.Banner(
                "A catalogue blocks an installed plugin",
                items=["sea 1.0.0: no licence", "moss 2.0.0: broken"],
                count_items=True,
            ),
        )
        banners.register(
            "zz-restart",
            lambda request: banners.Banner("Restart required.", items=["a", "b"]),
        )
        self.addCleanup(banners.unregister, "zz-blocked")
        self.addCleanup(banners.unregister, "zz-restart")
        self.log_in(self.admin)
        with mock.patch.object(health, "run", return_value=[]):
            response = self.client.get(HOME)
        self.assertContains(response, "sea 1.0.0: no licence")
        self.assertContains(response, "moss 2.0.0: broken")
        self.assertContains(response, 'class="ui-iconbtn-count">3<')

    def test_the_checks_are_cached(self):
        self.log_in(self.admin)
        with mock.patch.object(health, "run", return_value=[]) as run:
            self.client.get(HOME)
            self.client.get(reverse("manage:audit"))
        self.assertEqual(run.call_count, 1)

    def test_a_management_page_works_the_status_out_once(self):
        # The tabs and the bar both show it.
        self.log_in(self.admin)
        with mock.patch.object(
            status, "for_request", wraps=status.for_request
        ) as worked:
            self.client.get(reverse("manage:audit"))
        self.assertEqual(worked.call_count, 1)

    def test_the_icon_bar_on_other_pages_for_admins_only(self):
        # Management carries the count, the Status tab too. The bar has no Status button. With a
        # count, Management leads to the Status tab.
        failing = health.Check("disk", health.FAIL, "1 MB free")
        self.log_in(self.admin)
        with mock.patch.object(health, "run", return_value=[failing]):
            page = self.client.get(reverse("manage:audit")).content.decode()
        self.assertIn(
            f'class="ui-iconbtn ui-iconbtn--fail" href="{reverse("manage:dashboard")}"',
            page,
        )
        self.assertIn('class="ui-iconbtn-count">1<', page)
        self.assertIn('class="manage-nav-count manage-nav-count--fail">1<', page)
        self.assertNotIn("#ui-i-pulse", page)
        cache.clear()
        with mock.patch.object(health, "run", return_value=[]):
            page = self.client.get(reverse("manage:audit")).content.decode()
        self.assertIn(f'class="ui-iconbtn" href="{reverse("manage:index")}"', page)
        self.assertNotIn("ui-iconbtn--", page)
        self.assertNotIn("ui-iconbtn-count", page)
        self.assertNotIn("manage-nav-count", page)
        self.log_in(self.gm)
        with mock.patch.object(health, "run", return_value=[failing]):
            page = self.client.get(reverse("manage:audit")).content.decode()
        self.assertNotIn("ui-iconbtn--", page)
        self.assertNotIn("manage-nav-count", page)


CHANGELOG = """# Changelog

Intro.

<!-- towncrier release notes start -->

## 1.1.0 (2027-01-10)

### Added

- A cockpit. It has cards.
- Covers for
  games, with a [link](https://example.org).

### Fixed

- A bug.

## 1.0.1 (2026-12-09)

### Fixed

- Markers no longer sit on a box.
"""


class WhatsNewTests(SimpleTestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.path = folder / "CHANGELOG.md"
        self.path.write_text(CHANGELOG, encoding="utf-8")

    def test_the_installed_version(self):
        release = whatsnew.current("1.1.0", path=self.path)
        self.assertEqual((release.version, release.date), ("1.1.0", "2027-01-10"))
        self.assertEqual([title for title, _ in release.groups], ["Added", "Fixed"])
        self.assertEqual(len(release.entries), 3)
        first, second = release.groups[0][1]
        self.assertEqual(first.summary, "<p>A cockpit.</p>")
        self.assertIn('<a href="https://example.org">link</a>', second.html)

    def test_a_development_version_shows_the_release_before(self):
        self.assertEqual(
            whatsnew.current("1.1.0.dev0", path=self.path).version, "1.0.1"
        )
        self.assertIsNone(whatsnew.current("0.9.0", path=self.path))

    def test_a_development_version_shows_the_fragments_since_the_release(self):
        changes = self.path.parent / "changes"
        changes.mkdir()
        (changes / "README.md").write_text("# Fragments", encoding="utf-8")
        (changes / "+b.fixed.md").write_text("A fix. More.\n", encoding="utf-8")
        (changes / "+a.added.md").write_text("A *new* thing.\n", encoding="utf-8")
        (changes / "7.added.md").write_text("Another.\n", encoding="utf-8")
        release = whatsnew.current("1.1.0.dev0", path=self.path)
        self.assertEqual((release.version, release.since), ("1.1.0.dev0", "1.0.1"))
        self.assertEqual([title for title, _ in release.groups], ["Added", "Fixed"])
        self.assertEqual(
            [entry.summary for entry in release.entries],
            ["<p>A <em>new</em> thing.</p>", "<p>Another.</p>", "<p>A fix.</p>"],
        )
        # A release ignores them, and so does a checkout without any.
        self.assertEqual(whatsnew.current("1.1.0", path=self.path).since, "")
        for fragment in changes.glob("*.*.md"):
            fragment.unlink()
        self.assertEqual(
            whatsnew.current("1.1.0.dev0", path=self.path).version, "1.0.1"
        )

    def test_no_changelog(self):
        self.assertIsNone(
            whatsnew.current("1.0.0", path=self.path.with_name("none.md"))
        )

    def test_the_package_carries_the_changelog(self):
        release = whatsnew.current("1.0.1")
        self.assertIsNotNone(release, whatsnew.CHANGELOG)
        self.assertEqual(release.version, "1.0.1")
        self.assertTrue(release.entries)
