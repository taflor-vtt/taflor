"""Template tags of the management UI: ``{% manage_banners %}`` (``manage.banners``) and
``{% manage_game_url game "documents" %}``, the address of a game's screen wherever the host
mounts it (``manage.games.links``)."""

from django import template

from taflor_server.manage import banners
from taflor_server.manage.games.links import screen_url

register = template.Library()


@register.inclusion_tag("taflor_manage/_banners.html", takes_context=True)
def manage_banners(context):
    request = context.get("request")
    if request is None or getattr(request, "manage", None) is None:
        return {"banners": []}
    return {"banners": banners.for_request(request), "next": request.get_full_path()}


@register.simple_tag
def manage_game_url(game, name="index", *args):
    """The address of the screen ``name`` of ``game`` (``links.screen_url``)."""
    return screen_url(game, name, *args)
