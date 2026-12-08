"""Template tags of the management UI: ``{% manage_banners %}`` (``manage.banners``)."""

from django import template

from taflor_server.manage import banners

register = template.Library()


@register.inclusion_tag("taflor_manage/_banners.html", takes_context=True)
def manage_banners(context):
    request = context.get("request")
    if request is None or getattr(request, "manage", None) is None:
        return {"banners": []}
    return {"banners": banners.for_request(request), "next": request.get_full_path()}
