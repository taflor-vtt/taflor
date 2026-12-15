"""Template tags of the design system's shell (``taflor_ui/base.html``).

``{% ui_status as status %}``: the instance's status for an instance admin
(``manage.status.Status``: what needs a look, its count, the dashboard's address), else None.
It is worked out once per request: a management page asks in its tabs and in the bar.

``{% ui_manage_url as manage_url %}``: the management UI's start page for a user who may open
it (an instance admin or a game's GM, as the standalone home's link), else None. Also None
where the host doesn't mount the management UI.
"""

from django import template
from django.urls import NoReverseMatch, reverse

register = template.Library()


@register.simple_tag(takes_context=True)
def ui_manage_url(context):
    user = context.get("user")
    if user is None or not user.is_authenticated:
        return None
    try:
        url = reverse("manage:index")
    except NoReverseMatch:
        return None
    from taflor_server.manage.access import access_of

    access = access_of(user)
    if access.is_admin or access.led_game_ids:
        return url
    return None


@register.simple_tag(takes_context=True)
def ui_status(context):
    request = context.get("request")
    user = context.get("user")
    if request is None or user is None or not user.is_authenticated:
        return None
    # A page that has it already (the cockpit) passes it.
    if "status" in context:
        return context["status"]
    if not hasattr(request, "_taflor_ui_status"):
        from taflor_server.manage import status

        request._taflor_ui_status = status.for_request(request)
    return request._taflor_ui_status
