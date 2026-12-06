"""The prop library's admin: names per language, the import link (parity C19)."""

from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server.models import TableProp
from taflor_server.testing.fixtures import make_user


class PropAdminTests(TestCase):
    def setUp(self):
        self.admin = make_user("prop-admin", is_staff=True, is_superuser=True)
        self.client.force_login(self.admin)
        self.prop = TableProp.objects.create(
            identifier="candle",
            names={"en": "Candle", "de": "Kerze", "fr": "Bougie"},
            procedural=TableProp.PROCEDURAL_CANDLE,
        )
        self.url = reverse("admin:table_tableprop_change", args=[self.prop.pk])

    def form_data(self, **changes):
        """The change form as the browser sends it, with ``changes``."""
        form = self.client.get(self.url).context["adminform"].form
        data = {}
        for name in form.fields:
            value = form[name].value()
            if value is None or value is False or name in ("model_file", "preview"):
                continue
            data[name] = "on" if value is True else value
        return {**data, **changes}

    def test_each_language_has_its_own_name_field(self):
        response = self.client.get(self.url)
        form = response.context["adminform"].form
        self.assertNotIn("names", form.fields)
        self.assertEqual(form["name_en"].value(), "Candle")
        self.assertEqual(form["name_de"].value(), "Kerze")
        self.assertContains(response, 'name="name_de"')
        self.assertNotContains(response, 'name="names"')

    def test_saving_keeps_other_languages_and_drops_an_emptied_one(self):
        response = self.client.post(
            self.url, self.form_data(name_en=" Wax candle ", name_de="")
        )
        self.assertEqual(response.status_code, 302)
        self.prop.refresh_from_db()
        self.assertEqual(self.prop.names, {"en": "Wax candle", "fr": "Bougie"})

    def test_a_new_prop_takes_its_names(self):
        data = self.form_data(identifier="lamp", name_en="Lamp", name_de="Lampe")
        response = self.client.post(reverse("admin:table_tableprop_add"), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            TableProp.objects.get(identifier="lamp").names,
            {"en": "Lamp", "de": "Lampe"},
        )

    @override_settings(LANGUAGES=[("en", "English")])
    def test_the_fields_follow_the_sites_languages(self):
        form = self.client.get(self.url).context["adminform"].form
        self.assertIn("name_en", form.fields)
        self.assertNotIn("name_de", form.fields)
        self.client.post(self.url, self.form_data(name_en="Candle"))
        self.prop.refresh_from_db()
        self.assertEqual(self.prop.names["de"], "Kerze")

    def test_the_list_links_the_import_page(self):
        changelist = reverse("admin:table_tableprop_changelist")
        response = self.client.get(changelist)
        self.assertContains(
            response, f'href="{reverse("admin:table_tableprop_import")}"'
        )
        # Who may only change props can't import them, so sees no link.
        editor = make_user("prop-editor", is_staff=True)
        editor.user_permissions.add(
            Permission.objects.get(codename="view_tableprop"),
            Permission.objects.get(codename="change_tableprop"),
        )
        self.client.force_login(editor)
        response = self.client.get(changelist)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, reverse("admin:table_tableprop_import"))
