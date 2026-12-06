"""Settings to run the test runner's own tests without the table app.

    DATABASE_NAME=<name> uv run python manage.py test taflor_server.testing.tests \
        --settings=taflor_server.testing.tests.smoke_settings

The runner's tests also start runs of ``sample_suite`` with these settings.
"""

import os

os.environ.setdefault("SECRET_KEY", "taflor-runner-smoke")

from taflor_server.standalone.settings import *

DEBUG = False
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
]
MIDDLEWARE = []
# No URLs: the system checks must not import the table's views.
ROOT_URLCONF = __name__
urlpatterns = []
