"""Helpers for the tests of the registry's tools."""

import datetime

REVIEWED = {"by": "ci", "at": datetime.datetime(2026, 12, 11, 7, 30, tzinfo=datetime.UTC)}


def listing(**fields):
    data = {"owner": "taflor", "source": "https://lorebase.eu/taflor/plugins"}
    data.update(fields)
    return data
