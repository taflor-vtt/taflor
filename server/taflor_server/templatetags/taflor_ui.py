"""Template tags of the design system's shell (``taflor_ui/base.html``).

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
