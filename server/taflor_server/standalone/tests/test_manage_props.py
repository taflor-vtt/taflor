"""The props library in the management UI (UI-3): the list, a prop's settings, the import by
link, search and upload with ``prop_import``, and who may open it."""

import hashlib

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server.models import AuditEntry, TableProp
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld
from taflor_server.standalone.tests.test_manage import StrictPolicyMixin
from taflor_server.tests.fakeweb import FakeResponse, FakeWeb
from taflor_server.tests.test_prop_import import POLY_PIZZA_MODEL, png_bytes, tiny_glb

PROPS = reverse("manage:props")
IMPORT = reverse("manage:prop_import")


def make_prop(identifier, *, active=True, **fields):
    prop = TableProp(
        identifier=identifier,
        names={"en": identifier.title(), "de": f"{identifier.title()} (de)"},
        is_active=active,
        **fields,
    )
    prop.model_file.save(f"{identifier}.glb", ContentFile(tiny_glb()), save=False)
    prop.save()
    return prop


def audit_rows(action):
    return list(AuditEntry.objects.filter(action=action).order_by("pk"))


@override_settings(TABLE_HOST=HOST)
class PropsListTests(StrictPolicyMixin, StandaloneWorld, TestCase):
    def setUp(self):
        self.log_in(self.admin)

    def test_only_instance_admins_open_it(self):
        prop = make_prop("barrel")
        urls = (
            PROPS,
            IMPORT,
            reverse("manage:prop", args=[prop.pk]),
        )
        for user in (self.gm, self.player, self.stranger):
            self.log_in(user)
            for url in urls:
                with self.subTest(user=user.username, url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403)
                    self.assert_strict(response)
            response = self.client.post(
                reverse("manage:prop_active", args=[prop.pk]), {"active": "0"}
            )
            self.assertEqual(response.status_code, 403)
        prop.refresh_from_db()
        self.assertTrue(prop.is_active)
        self.client.logout()
        self.assertEqual(self.client.get(PROPS).status_code, 302)

    def test_it_is_in_the_admins_navigation_only(self):
        self.assertContains(
            self.client.get(reverse("manage:dashboard")), f'href="{PROPS}"'
        )
        self.log_in(self.gm)
        self.assertNotContains(
            self.client.get(reverse("manage:plugins")), f'href="{PROPS}"'
        )

    def test_an_empty_library_offers_the_import(self):
        response = self.client.get(PROPS)
        self.assertContains(response, "ui-empty")
        self.assertContains(response, f'href="{IMPORT}"')
        self.assert_strict(response)

    def test_the_list_shows_cards_with_counts_and_filters(self):
        make_prop("barrel")
        make_prop("lantern", active=False, light_color="#ffb35c")
        response = self.client.get(PROPS)
        self.assertEqual(response.status_code, 200)
        self.assert_strict(response)
        self.assertEqual(
            response.context["counts"], {"all": 2, "active": 1, "inactive": 1}
        )
        page = response.content.decode()
        self.assertIn("Barrel", page)
        self.assertIn("Lantern", page)
        self.assertNotIn("style=", page)
        self.assertNotRegex(page, r"<script(?![^>]*\bsrc=)")

        response = self.client.get(PROPS, {"state": "inactive"})
        self.assertEqual(
            [prop.identifier for prop in response.context["page"]], ["lantern"]
        )
        # The search reads the names in every language.
        response = self.client.get(PROPS, {"q": "barrel (de"})
        self.assertEqual(
            [prop.identifier for prop in response.context["page"]], ["barrel"]
        )
        response = self.client.get(PROPS, {"q": "nothing-like-it"})
        self.assertContains(response, "No 3D object matches.")

    def test_switching_on_and_off_keeps_the_filter(self):
        prop = make_prop("lantern", active=False)
        url = reverse("manage:prop_active", args=[prop.pk])
        response = self.client.post(
            url, {"active": "1", "back": "state=inactive&page=2&evil=https://x"}
        )
        self.assertRedirects(
            response, f"{PROPS}?state=inactive&page=2", fetch_redirect_response=False
        )
        prop.refresh_from_db()
        self.assertTrue(prop.is_active)
        self.client.post(url, {"active": "0"})
        prop.refresh_from_db()
        self.assertFalse(prop.is_active)
        # A row per change, none when nothing changes.
        self.client.post(url, {"active": "0"})
        [enable] = audit_rows("prop.enable")
        [disable] = audit_rows("prop.disable")
        self.assertEqual((enable.target, enable.actor), ("lantern", self.admin))
        self.assertEqual(disable.target, "lantern")
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_previews_from_the_uploads_origin_are_allowed(self):
        make_prop("barrel")
        with override_settings(MEDIA_URL="https://media.example/uploads/"):
            response = self.client.get(PROPS)
        self.assertIn(
            "img-src 'self' data: https://media.example",
            response["Content-Security-Policy"],
        )


@override_settings(TABLE_HOST=HOST)
class PropSettingsTests(StrictPolicyMixin, StandaloneWorld, TestCase):
    def setUp(self):
        self.log_in(self.admin)
        self.prop = make_prop("barrel")
        self.url = reverse("manage:prop", args=[self.prop.pk])

    def data(self, **changes):
        return {
            "name_en": "Barrel",
            "name_de": "Fass",
            "size": "0.8",
            "light_color": "",
            "light_radius": "3",
            "light_intensity": "1",
            "ordering": "0",
            "is_active": "on",
            "source": TableProp.SOURCE_OWN,
            "license": TableProp.LICENSE_OWN,
            "source_url": "",
            "author": "",
            "author_url": "",
            **changes,
        }

    def test_the_settings_save_names_size_and_light(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assert_strict(response)
        response = self.client.post(
            self.url, self.data(light_color="#ffb35c", light_flicker="on")
        )
        self.assertRedirects(response, PROPS, fetch_redirect_response=False)
        self.prop.refresh_from_db()
        self.assertEqual(self.prop.names, {"en": "Barrel", "de": "Fass"})
        self.assertEqual(self.prop.size, 0.8)
        self.assertEqual(self.prop.light_color, "#ffb35c")
        self.assertTrue(self.prop.light_flicker)
        # The identifier and the model stay.
        self.assertEqual(self.prop.identifier, "barrel")
        self.assertTrue(self.prop.model_file.name.endswith(".glb"))
        [row] = audit_rows("prop.change")
        self.assertEqual((row.target, row.actor), ("barrel", self.admin))
        self.assertEqual(
            row.detail["fields"],
            ["light_color", "light_flicker", "name_de", "size"],
        )
        # Saving it unchanged writes no row.
        self.client.post(self.url, self.data(light_color="#ffb35c", light_flicker="on"))
        self.assertEqual(len(audit_rows("prop.change")), 1)

    def test_wrong_values_show_again(self):
        response = self.client.post(self.url, self.data(size="0", light_color="red"))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "ui-error", count=2, status_code=400)
        self.prop.refresh_from_db()
        self.assertNotEqual(self.prop.light_color, "red")
        self.assertEqual(audit_rows("prop.change"), [])

    def test_cc_by_needs_the_author(self):
        response = self.client.post(
            self.url, self.data(license=TableProp.LICENSE_CC_BY_4, author="")
        )
        self.assertContains(
            response, "CC-BY licences need the author.", status_code=400
        )
        response = self.client.post(
            self.url, self.data(license=TableProp.LICENSE_CC_BY_4, author="Kenney")
        )
        self.assertEqual(response.status_code, 302)

    def test_delete_removes_the_prop_and_its_files(self):
        storage = self.prop.model_file.storage
        name = self.prop.model_file.name
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("manage:prop_delete", args=[self.prop.pk])
            )
        self.assertRedirects(response, PROPS, fetch_redirect_response=False)
        self.assertFalse(TableProp.objects.filter(pk=self.prop.pk).exists())
        self.assertFalse(storage.exists(name))
        [row] = audit_rows("prop.delete")
        self.assertEqual((row.target, row.actor), ("barrel", self.admin))
        self.assertEqual(row.detail, {"name": self.prop.name})


@override_settings(TABLE_HOST=HOST, POLY_PIZZA_API_KEY="pp-key")
class PropImportTests(StrictPolicyMixin, StandaloneWorld, TestCase):
    def setUp(self):
        self.log_in(self.admin)
        self.model = tiny_glb()
        self.web = FakeWeb(
            self,
            pages={
                "https://api.poly.pizza/v1.1/model/Ab12": FakeResponse(
                    POLY_PIZZA_MODEL
                ),
                "https://static.poly.pizza/Ab12.glb": FakeResponse(self.model),
                "https://static.poly.pizza/Ab12.webp": FakeResponse(png_bytes()),
                "https://api.poly.pizza/v1.1/search/barrel?limit=24": FakeResponse(
                    {
                        "total": 2,
                        "results": [
                            POLY_PIZZA_MODEL,
                            {
                                **POLY_PIZZA_MODEL,
                                "ID": "Nc1",
                                "Title": "NC Barrel",
                                "Licence": "CC-BY-NC 4.0",
                                "Thumbnail": "https://evil.example/nc.webp",
                            },
                        ],
                    }
                ),
            },
        )

    def test_one_link_leads_to_the_new_prop_switched_off(self):
        response = self.client.post(
            IMPORT, {"what": "links", "links": "https://poly.pizza/m/Ab12"}
        )
        prop = TableProp.objects.get()
        self.assertRedirects(
            response,
            reverse("manage:prop", args=[prop.pk]),
            fetch_redirect_response=False,
        )
        self.assertFalse(prop.is_active)
        self.assertEqual(prop.author, "Quaternius")
        [row] = audit_rows("prop.import")
        self.assertEqual((row.target, row.actor), (prop.identifier, self.admin))
        self.assertEqual(row.detail, {"source": prop.source, "license": prop.license})
        self.assertEqual(row.sha256, hashlib.sha256(self.model).hexdigest())

    def test_the_message_counts_in_the_pages_words(self):
        response = self.client.post(
            IMPORT,
            {
                "what": "links",
                "links": "https://poly.pizza/m/Ab12\nhttps://nowhere.example/x\n",
            },
            follow=True,
        )
        self.assertContains(
            response,
            "1 new 3D object. It is switched off until you offer it at the tables.",
        )

    def test_each_form_has_its_own_ids(self):
        page = self.client.get(IMPORT).content.decode()
        self.assertEqual(page.count('id="links-license"'), 1)
        self.assertEqual(page.count('id="upload-license"'), 1)
        self.assertNotIn('id="id_license"', page)

    def test_many_links_show_a_result_each(self):
        response = self.client.post(
            IMPORT,
            {
                "what": "links",
                "links": "https://poly.pizza/m/Ab12\nhttps://nowhere.example/x\n",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r.ok for r in response.context["results"]], [True, False])
        self.assertContains(response, "Wooden Barrel")
        self.assertContains(response, "ui-badge--fail")
        # Only the imported one has a row.
        self.assertEqual(len(audit_rows("prop.import")), 1)

    def test_the_search_allows_only_the_sites_thumbnails(self):
        response = self.client.get(IMPORT, {"site": "polypizza", "q": "barrel"})
        self.assertEqual(response.status_code, 200)
        self.assert_strict(response)
        self.assertContains(response, "Wooden Barrel")
        self.assertContains(response, "is-refused", count=1)
        self.assertContains(response, 'name="what" value="pick"', count=1)
        policy = response["Content-Security-Policy"]
        self.assertIn("https://static.poly.pizza", policy)
        self.assertNotIn("evil.example", policy)
        # The import page without a search shows no picture from elsewhere.
        self.assertNotIn(
            "poly.pizza", self.client.get(IMPORT)["Content-Security-Policy"]
        )

    def test_one_click_import_from_the_search(self):
        response = self.client.post(
            f"{IMPORT}?site=polypizza&q=barrel",
            {"what": "pick", "link": "https://poly.pizza/m/Ab12"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            TableProp.objects.filter(
                source_url="https://poly.pizza/m/Ab12", is_active=False
            ).exists()
        )
        # The results show again, the imported one as an update.
        self.assertContains(response, "Update")
        self.client.post(
            f"{IMPORT}?site=polypizza&q=barrel",
            {"what": "pick", "link": "https://poly.pizza/m/Ab12"},
        )
        first, again = audit_rows("prop.import")
        self.assertNotIn("note", first.detail)
        self.assertEqual(again.detail["note"], "updated")

    def test_an_upload_becomes_a_prop(self):
        upload = SimpleUploadedFile(
            "crate.glb", self.model, content_type="model/gltf-binary"
        )
        response = self.client.post(
            IMPORT,
            {
                "what": "upload",
                "file": upload,
                "name": "Crate",
                "license": TableProp.LICENSE_CC0,
            },
        )
        prop = TableProp.objects.get()
        self.assertRedirects(
            response,
            reverse("manage:prop", args=[prop.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(prop.name, "Crate")
        [row] = audit_rows("prop.import")
        self.assertEqual(row.target, prop.identifier)
        self.assertEqual(row.sha256, hashlib.sha256(self.model).hexdigest())

    def test_a_cc_by_upload_without_author_shows_again(self):
        upload = SimpleUploadedFile("crate.glb", self.model)
        response = self.client.post(
            IMPORT,
            {"what": "upload", "file": upload, "license": TableProp.LICENSE_CC_BY_4},
        )
        self.assertEqual(response.status_code, 400)
        self.assertContains(
            response, "CC-BY licences need the author.", status_code=400
        )
        self.assertFalse(TableProp.objects.exists())
        self.assertEqual(audit_rows("prop.import"), [])
