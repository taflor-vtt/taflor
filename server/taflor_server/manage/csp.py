"""The strict Content Security Policy of the management UI and the setup wizard (SPEC §11.3).

These pages load nothing but their own stylesheet and htmx from the static files: no inline
script or style, no frames, no plugin origin. The policy is always enforced, whatever
``TABLE_CSP`` says for the table page. The one exception is pictures: a view may name more
image origins on its response (``allow_images``), as the props library does for the uploads
and for the thumbnails of a model search.
"""

from functools import wraps

from django.utils.csp import CSP, build_policy

from taflor_server.csp import _sources, static_origin


def manage_policy():
    """The policy as a dict of directives. The static origin joins ``'self'`` when the static
    files come from elsewhere (``TABLE_STATIC_ORIGIN`` or an absolute ``STATIC_URL``)."""
    static = static_origin()
    return {
        "default-src": [CSP.NONE],
        "script-src": _sources(CSP.SELF, static),
        "style-src": _sources(CSP.SELF, static),
        "img-src": _sources(CSP.SELF, static, "data:"),
        "font-src": _sources(CSP.SELF, static),
        "connect-src": [CSP.SELF],
        "frame-src": [CSP.NONE],
        "object-src": [CSP.NONE],
        "base-uri": [CSP.NONE],
        "form-action": [CSP.SELF],
        "frame-ancestors": [CSP.NONE],
    }


def allow_images(response, origins):
    """Let ``response`` show pictures from ``origins`` too (``https://host`` strings), on top of
    ``manage_policy``'s own. Scripts, styles and requests stay as strict as before."""
    origins = {origin for origin in origins if origin}
    response.manage_img_src = sorted(
        {*getattr(response, "manage_img_src", ()), *origins}
    )
    return response


def strict_policy(view):
    """Send ``manage_policy`` as ``Content-Security-Policy`` with the response of ``view`` (a
    view function; ``method_decorator`` for a class). It replaces a policy that is already
    there, which can only be a looser one."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        # str(): the names are enum members, and a WSGI server takes only str.
        response.headers.pop(str(CSP.HEADER_REPORT_ONLY), None)
        policy = manage_policy()
        extra = [origin for origin in getattr(response, "manage_img_src", ()) if origin]
        if extra:
            policy["img-src"] = [*policy["img-src"], *extra]
        response.headers[str(CSP.HEADER_ENFORCE)] = build_policy(policy)
        return response

    return wrapped
