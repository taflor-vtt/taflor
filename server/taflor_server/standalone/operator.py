"""The operator's configuration of a standalone instance (SPEC §2.1, §2.5, §10.10).

The operator sets instance settings in two places that the setup wizard and the management UI
never write: environment variables and the file ``taflor.toml`` in the data directory
(``TABLE_DATA_DIR``, or the path in ``TAFLOR_CONFIG``). ``instance_setting`` reads them in that
order, before the values stored in the database and the defaults, and a key either of them sets
is locked: the UI shows it as "set by the operator" and offers no change.

``taflor.toml`` has one table per section of the keys in ``KEYS``::

    [setup]
    preset = "hosted"          # a preset shipped in standalone/presets/

    [instance]
    name = "Nordlicht"

    [plugins]
    sources = ["bundled", "catalog"]

A preset is a ``taflor.toml`` fragment shipped with Taflor (§2.5). The file's own keys override
it, and everything it sets is locked like the file. Taflor reads the file once, at start: a
change needs a restart, as a change to env does. A file that isn't valid TOML, an unknown section
or key and a value of the wrong type stop the start with the file and the line.

``KEYS`` is the table of every instance setting with its type, so each source reads a value the
same way: ``TAFLOR_INSTANCE_NAME=2026`` and ``name = "2026"`` are both the text "2026", and
``name = 2026`` in the file is refused. Only these keys read env, so a ``TAFLOR_`` variable that
belongs to the process (``PROCESS_ENV``) never becomes one.
"""

import json
import logging
import re
import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from taflor_server.installs.policy import GM_TIERS, SOURCES, STANDALONE_DEFAULTS, TIERS
from taflor_server.standalone.environment import FILE_SUFFIX, env_value

logger = logging.getLogger(__name__)

#: Where the presets live: ``<name>.toml``.
PRESETS_DIR = Path(__file__).resolve().parent / "presets"


@dataclass(frozen=True)
class Key:
    """An instance setting: ``kind`` is ``text``, ``list`` (of texts), ``int``, ``bool``,
    ``providers`` (the ``[auth.oidc.<name>]`` tables, ``accounts.providers``) or ``sources``
    (``[extensions.sources]``, a source text per Django app).
    ``choices`` limits a text or every item of a list. ``env`` names more variables that set it,
    after the one ``instance_setting_env`` gives. ``file_only`` keys come only from the file
    (``[setup]``): env and the database never set them."""

    kind: str
    choices: tuple = ()
    env: tuple = ()
    file_only: bool = False


def _presets():
    return tuple(sorted(path.stem for path in PRESETS_DIR.glob("*.toml")))


KEYS = {
    # [setup]: what kind of instance this is (§2.1, §2.5).
    "setup.preset": Key("text", choices=_presets(), file_only=True),
    "setup.mode": Key("text", choices=("standalone", "preconfigured"), file_only=True),
    # The instance (§2.1), set by the setup wizard unless the operator sets them.
    "instance.name": Key("text"),
    "instance.public_url": Key("text"),
    "instance.language": Key("text"),
    "instance.time_zone": Key("text"),
    "auth.methods": Key("list"),
    # The OIDC providers the file sets (accounts.providers): the database keeps its own under
    # the same key, and a client secret comes from the file or env only.
    "auth.oidc": Key("providers", file_only=True),
    "games.creators": Key("text", choices=("users", "admins")),
    # Plugins and security (§10.10).
    "plugins.sources": Key("list", choices=SOURCES),
    "plugins.catalogs": Key("list"),
    "plugins.allow_tiers": Key("list", choices=TIERS),
    "plugins.gm_may_install": Key("list", choices=GM_TIERS),
    "plugins.max_archive_mb": Key("int"),
    "plugins.game_quota_mb": Key("int"),
    "plugins.preinstalled": Key("list"),
    "plugins.required": Key("list"),
    "plugins.locked": Key("list"),
    "plugins.plugin_csp": Key("text", choices=("allow", "deny")),
    "plugins.frames_origin": Key("text"),
    "plugins.github_token": Key("text"),
    "security.safe_mode": Key("bool", env=("TABLE_SAFE_MODE",)),
    # The server extensions (§9.5). The settings read enabled and sources before Django starts,
    # so they come from the file only. ui_install: whether the management UI may install them
    # (the extension commands of the operator always may), off in the hosted preset.
    "extensions.enabled": Key("list", file_only=True),
    "extensions.sources": Key("sources", file_only=True),
    "extensions.ui_install": Key("bool"),
    # The hosts the management UI installs git sources from (https, public addresses only).
    "extensions.git_hosts": Key("list"),
    # The game import (§11.4): read from env and the file only, never the database.
    "import.max_archive_mb": Key("int"),
    "import.max_uncompressed_mb": Key("int"),
    "import.max_entries": Key("int"),
}

#: The ``TAFLOR_`` variables that are settings of the process, not instance settings.
PROCESS_ENV = frozenset(
    {
        "TAFLOR_PLUGIN_BUNDLES",
        "TAFLOR_WORKERS",
        "TAFLOR_PORT",
        "TAFLOR_BIND",
        "TAFLOR_VERSION",
        "TAFLOR_CONFIG",
        "TAFLOR_EXTENSIONS_SKIP",
        # The unattended setup's administrator (setup.unattended), each also from a file.
        *(
            name + suffix
            for name in (
                "TAFLOR_ADMIN_USERNAME",
                "TAFLOR_ADMIN_EMAIL",
                "TAFLOR_ADMIN_PASSWORD",
            )
            for suffix in ("", FILE_SUFFIX)
        ),
    }
)

TRUE = {"1", "true", "yes", "on"}
FALSE = {"0", "false", "no", "off"}


def instance_setting_env(key):
    """The environment variable that sets ``key``: ``TAFLOR_`` and the key in capitals with
    ``_`` for each dot (``instance.name`` is ``TAFLOR_INSTANCE_NAME``)."""
    return "TAFLOR_" + key.upper().replace(".", "_")


def env_names(key):
    """Every variable that sets ``key``, in the order they count. None for a file-only or an
    unknown key."""
    spec = KEYS.get(key)
    if spec is None or spec.file_only:
        return ()
    return (instance_setting_env(key), *spec.env)


assert (
    not {
        name + suffix
        for key in KEYS
        for name in env_names(key)
        for suffix in ("", FILE_SUFFIX)
    }
    & PROCESS_ENV
)


# --- env ---------------------------------------------------------------------------------------


def _parse_env(spec, raw):
    """``raw`` read as ``spec``'s kind, or raise ``ValueError``."""
    if spec.kind == "list":
        if raw.startswith("["):
            value = json.loads(raw)
            if not isinstance(value, list) or not all(
                isinstance(v, str) for v in value
            ):
                raise ValueError("no list of texts")
        else:
            value = [item.strip() for item in raw.split(",") if item.strip()]
    elif spec.kind == "int":
        if not re.fullmatch(r"[0-9]+", raw):
            raise ValueError("no whole number")
        value = int(raw)
    elif spec.kind == "bool":
        if raw.lower() not in TRUE | FALSE:
            raise ValueError("not true or false")
        value = raw.lower() in TRUE
    else:
        value = raw
    _check_choices(spec, value)
    return value


def _check_choices(spec, value):
    if not spec.choices:
        return
    values = value if spec.kind == "list" else [value]
    wrong = [v for v in values if v not in spec.choices]
    if wrong:
        raise ValueError(
            f"{', '.join(map(repr, wrong))} isn't one of {', '.join(spec.choices)}"
        )


def from_env(key):
    """``(value, variable)`` for the variable that sets ``key``, or None. The variable with
    ``_FILE`` names a file with the value instead (``environment.env_value``), for secrets such
    as ``TAFLOR_PLUGINS_GITHUB_TOKEN_FILE``. A value that doesn't fit the key's type is ignored
    with a warning, as if unset."""
    spec = KEYS.get(key)
    for name in env_names(key):
        raw = env_value(name)
        if raw.strip() == "":
            continue
        try:
            return _parse_env(spec, raw.strip()), name
        except ValueError as error:
            logger.warning("%s is ignored: %s", name, error)
    return None


# --- taflor.toml -------------------------------------------------------------------------------


def operator_file():
    """The path of the operator file: ``TAFLOR_CONFIG`` (the setting), else ``taflor.toml`` in
    the data directory."""
    configured = getattr(settings, "TAFLOR_CONFIG", "")
    if configured:
        return Path(configured)
    return Path(settings.TABLE_DATA_DIR) / "taflor.toml"


def _line_of(text, section, name):
    """The line (1-based) of ``name = …`` in ``[section]`` of ``text``, or None."""
    current = None
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        header = re.fullmatch(r"\[\s*([A-Za-z0-9_.-]+)\s*\]\s*(#.*)?", stripped)
        if header:
            current = header.group(1)
        elif current == section and re.match(
            rf"{re.escape(name)}\s*=|\"{re.escape(name)}\"\s*=", stripped
        ):
            return number
        elif (
            section is None
            and current is None
            and re.match(rf"{re.escape(name)}\s*=", stripped)
        ):
            return number
    return None


def _check_value(spec, value):
    """Whether ``value`` from TOML fits ``spec``: ``ValueError`` if not."""
    if spec.kind == "providers":
        from taflor_server.standalone.accounts import providers

        providers.check(value)
        return
    if spec.kind == "sources":
        _check_sources(value)
        return
    expected = {
        "text": str,
        "int": int,
        "bool": bool,
        "list": list,
    }[spec.kind]
    if spec.kind == "int" and isinstance(value, bool):
        raise ValueError("must be a whole number")
    if not isinstance(value, expected):
        raise ValueError(
            {
                "text": 'must be text in quotes, e.g. "2026"',
                "int": "must be a whole number",
                "bool": "must be true or false",
                "list": 'must be a list of texts, e.g. ["a", "b"]',
            }[spec.kind]
        )
    if spec.kind == "list" and not all(isinstance(v, str) for v in value):
        raise ValueError('must be a list of texts, e.g. ["a", "b"]')
    if spec.kind == "int" and value < 0:
        raise ValueError("must not be negative")
    _check_choices(spec, value)


def _check_sources(value):
    """``[extensions.sources]``: a source per Django app, as ``ext_install.pipeline`` reads it."""
    from taflor_server.standalone.ext_install.pipeline import (
        APP,
        PipelineError,
        parse_source,
    )

    if not isinstance(value, dict):
        raise ValueError(
            'must be a table of sources, e.g. pbta_table = "pip:pbta-table==1.2.0"'
        )
    for app, source in value.items():
        if not APP.fullmatch(app):
            raise ValueError(f"names {app!r}, which is no Python module path")
        if not isinstance(source, str):
            raise ValueError(f"{app} must be a source in quotes")
        try:
            parse_source(source)
        except PipelineError as error:
            raise ValueError(f"{app}: {error}") from None


def parse(text, path):
    """The settings ``text`` (TOML) sets, as ``{key: value}``. ``path`` names the file in the
    errors. Raises ``ImproperlyConfigured`` with the file and line for TOML that doesn't parse,
    an unknown section or key and a value of the wrong type."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ImproperlyConfigured(f"{path}: {error}") from None
    values = {}
    for section, table in data.items():
        if not isinstance(table, dict):
            line = _line_of(text, None, section)
            raise ImproperlyConfigured(
                f"{path}, line {line}: {section} is no section. Put the keys into a table such "
                f"as [instance] or [plugins]."
            )
        for name, value in table.items():
            key = f"{section}.{name}"
            spec = KEYS.get(key)
            line = _line_of(text, section, name)
            where = f"{path}, line {line}" if line else str(path)
            if spec is None:
                known = ", ".join(
                    sorted(k for k in KEYS if k.startswith(section + "."))
                )
                hint = (
                    f" The keys of [{section}] are {known}."
                    if known
                    else " Its sections are "
                    + ", ".join(sorted({k.split(".")[0] for k in KEYS}))
                    + "."
                )
                raise ImproperlyConfigured(f"{where}: {key} is no setting.{hint}")
            try:
                _check_value(spec, value)
            except ValueError as error:
                raise ImproperlyConfigured(f"{where}: {key} {error}.") from None
            values[key] = value
    return values


@dataclass(frozen=True)
class Operator:
    """What the operator file sets: ``values`` by key, ``origins`` by key (``"taflor.toml"`` or
    ``"preset hosted"``), and the ``path`` read."""

    path: Path
    values: dict
    origins: dict


@cache
def _load(path):
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Operator(path, {}, {})
    except (OSError, UnicodeDecodeError) as error:
        raise ImproperlyConfigured(f"{path}: can't be read: {error}") from None
    own = parse(text, path)
    values, origins = {}, {}
    preset = own.get("setup.preset")
    if preset:
        preset_path = PRESETS_DIR / f"{preset}.toml"
        for key, value in parse(
            preset_path.read_text(encoding="utf-8"), preset_path
        ).items():
            values[key] = value
            origins[key] = f"preset {preset}"
    for key, value in own.items():
        values[key] = value
        origins[key] = path.name
    return Operator(path, values, origins)


def operator():
    """The operator file of this instance, read once per process (``reset`` forgets it)."""
    return _load(operator_file())


def reset():
    """Forget the operator file read, so the next call reads it again (tests)."""
    _load.cache_clear()


def from_file(key):
    """``(value, origin)`` that the operator file or its preset sets for ``key``, or None."""
    current = operator()
    if key in current.values:
        return current.values[key], current.origins[key]
    return None


def check_at_start():
    """Read the operator file now, so a broken one stops the start (``AppConfig.ready``), and
    every instance setting's variables, so a ``_FILE`` that can't be read stops it too."""
    for key in KEYS:
        from_env(key)
    current = operator()
    if current.values:
        logger.info("%s sets %s", current.path, ", ".join(sorted(current.values)))


# --- the limits of the game import ---------------------------------------------------------------


def import_limits():
    """``[import]`` of §11.4 for this instance: the keys env or taflor.toml set. The settings
    name it as ``TABLE_IMPORT``, and ``taflor_server.transfer.limits`` fills in the rest."""
    found = {}
    for key in KEYS:
        section, name = key.split(".", 1)
        if section != "import":
            continue
        value = from_env(key) or from_file(key)
        if value is not None:
            found[name] = value[0]
    return found


# --- the policy of the plugin pipeline ---------------------------------------------------------


def plugin_policy():
    """The ``[plugins]`` and ``[security]`` keys of §10.10 for this instance, every key filled:
    env, then taflor.toml and its preset, then the database, then the standalone defaults
    (``installs.policy.STANDALONE_DEFAULTS``). The
    settings name it as ``TABLE_PLUGINS``, and ``taflor_server.installs.policy`` calls it on each
    use, so it reads the database then, never at import."""
    from taflor_server.standalone.models import instance_settings

    defaults = {
        f"{section}.{name}": value
        for section, table in STANDALONE_DEFAULTS.items()
        for name, value in table.items()
    }
    values = instance_settings(defaults)
    policy = {}
    for key, value in values.items():
        section, name = key.split(".", 1)
        policy.setdefault(section, {})[name] = value
    return policy
