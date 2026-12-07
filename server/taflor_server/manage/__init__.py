"""The management UI (SPEC §11): server-rendered screens for instance admins and GMs.

A plain package of views without models, so a host mounts it under a path of its choice
(``include("taflor_server.manage.urls")``; the standalone host at ``manage/``). Its pages:

- never load the table client or a plugin's JS or CSS, so they work with broken plugins and in
  safe mode (§11.2)
- send a strict Content Security Policy of their own (``manage.csp``, §11.3)
- need an instance admin, or a GM for the screens §11.1 opens to GMs (``manage.access``)
- use htmx, vendored as one static file, only to refresh parts of a page. Every page works
  without it.

``manage.sections`` is the registry of the screens in the navigation, so a host adds its own
(the standalone host its users) without the core importing it.
"""
