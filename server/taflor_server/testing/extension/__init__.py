"""A server extension for Taflor's tests (SPEC §9): a Django app with a ``table_extension``
descriptor and one page at ``x/test-extension/``. Only the test settings install it, and only
from the repository: the wheel and the sdist leave it out. The loader tests check it next to
descriptors of their own (``tests/test_extensions.py``)."""
