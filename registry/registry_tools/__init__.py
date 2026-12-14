"""The registry's tools that the service uses: the listing format (entries), Taflor's install
validator and fetcher (validate, fetch), versions (semver) and the queue's rule (promote). They came
from the package ``registry`` of taflor/registry, whose index build and signing stay there.

Importing a module has no side effects. ``validate`` and ``fetch`` use taflor-server, which needs
Django: they configure it on first use, unless the caller (such as the submission service) has
configured it already.
"""

#: The largest archive or wheel the registry lists (SPEC §10.12).
MAX_SIZE = 20 * 1000 * 1000

#: The manifest fields added in Taflor 1.2. A version whose manifest uses one gets no
#: ``manifest`` in the index, so Taflor 1.1 leaves it out (SPEC §10.12).
FIELDS_1_2 = frozenset(
    {
        "icon",
        "media",
        "category",
        "tags",
        "systems",
        "languages",
        "bugs",
        "changelog",
        "readme",
        "source",
        "compatibility",
    }
)
