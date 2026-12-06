"""The stand-in host: a game-platform-like host for Taflor's tests (SPEC §12.1, §13.3).

A Django app (label ``standin``) that only the test settings install. Its generic models
(campaigns, plots, characters, pets, vehicles, foes, handouts, locations, wiki pages) and
``StandInHost`` exercise every host interface the way a real host such as PhaseSix would,
so the core's host-specific paths are tested without one. See ``host.py``.
"""
