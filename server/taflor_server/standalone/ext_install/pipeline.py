"""Installing the server extensions of a standalone instance (SPEC §9.5).

A source is one of:

- ``pip:<requirement>``, such as ``pip:pbta-table==1.2.0``: a wheel from the package index.
  It resolves to one exact version and the wheel's hash.
- ``git+https://<host>/<path>@<tag or commit>``: cloned at that ref, built into a wheel with
  ``uv build``. The lock keeps the commit.
- ``path:/<folder>``: built into a wheel with ``uv build``.
- ``registry:<id>`` or ``registry:<id>@<version>``: the wheel the signed official registry index
  lists, from its mirror, pinned by the index's sha256 (``registry``).

A built or downloaded wheel goes to ``extensions/wheels/`` with its sha256, since ``--require-hashes`` refuses
VCS and folder requirements. Every install, removal and rebuild builds a new venv next to the old
one and swaps it in only when everything is in:

1. Each extension's own wheel, without its dependencies (``--no-deps --require-hashes``).
2. Its requirements, read from the installed wheel's metadata. A requirement the core's own
   packages satisfy is dropped: an extension never brings a second Django. One the core can't
   satisfy (another Django version) refuses the extension.
3. The rest is resolved by ``uv pip compile`` with the core's installed versions as
   constraints, binary only (``--only-binary :all:``), with hashes, and installed with
   ``--no-deps --require-hashes``. The packages of the core are left out of what is installed.

uv doesn't see the core's packages from inside a venv layered on them, so the pipeline does
steps 2 and 3 itself instead of letting uv install dependencies. At run time the settings put
the venv's site-packages after the core's (``lockfile.settings_apps``).

``Runner`` runs uv and git. The tests replace it.
"""

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from urllib.parse import urlsplit

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from taflor_server.standalone.ext_install import lockfile

#: The entry-point group a package announces its Django app in (§9.5).
ENTRY_POINT_GROUP = "taflor.extensions"
GIT_URL = re.compile(r"git\+(https://[^\s@]+(?:/[^\s@]+)*?)@([A-Za-z0-9._/+-]+)")
COMMIT = re.compile(r"[0-9a-f]{40}")
#: ``registry:<id>[@<version>]``: a plugin id (SPEC §7.3) and a semver version.
REGISTRY_SOURCE = re.compile(
    r"registry:([a-z0-9][a-z0-9-]{1,31})(?:@([0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?))?"
)
APP = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
#: How long one uv or git call may take.
TIMEOUT_SECONDS = 15 * 60


#: A built wheel in the lock: ``<sha256>/<file>.whl`` below ``wheels/``.
WHEEL_PATH = re.compile(r"[0-9a-f]{64}/[A-Za-z0-9_.+-]+\.whl")
SHA256 = re.compile(r"[0-9a-f]{64}")
#: The build requirements of a project without ``[build-system]`` (PEP 517).
DEFAULT_BUILD_REQUIRES = ["setuptools>=40.8.0"]


class PipelineError(Exception):
    """An install, removal or rebuild that can't go on: the message is for the operator."""


# --- sources -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """A parsed source: ``kind`` is ``pip``, ``git``, ``path`` or ``registry`` (``requirement``
    is the listing's id, ``ref`` the version named or "")."""

    text: str
    kind: str
    requirement: str = ""
    url: str = ""
    ref: str = ""
    path: str = ""


def parse_source(text):
    """The ``Source`` of ``text``, or ``PipelineError`` naming the forms."""
    text = (text or "").strip()
    if text.startswith("pip:"):
        requirement = text[4:].strip()
        try:
            parsed = Requirement(requirement)
        except InvalidRequirement:
            parsed = None
        if parsed is None or parsed.url or parsed.marker:
            raise PipelineError(
                f"{text!r}: after pip: comes a requirement such as pbta-table==1.2.0"
            )
        return Source(text, "pip", requirement=requirement)
    if text.startswith("git+"):
        match = GIT_URL.fullmatch(text)
        if match is None:
            raise PipelineError(
                f"{text!r}: a git source is git+https://<host>/<path>@<tag or commit>"
            )
        return Source(text, "git", url=match[1], ref=match[2])
    if text.startswith("path:"):
        path = text[5:].strip()
        if not path.startswith("/"):
            raise PipelineError(f"{text!r}: a path source names an absolute folder")
        return Source(text, "path", path=path)
    if text.startswith("registry:"):
        match = REGISTRY_SOURCE.fullmatch(text)
        if match is None:
            raise PipelineError(
                f"{text!r}: a registry source is registry:<id> or registry:<id>@<version>"
            )
        return Source(text, "registry", requirement=match[1], ref=match[2] or "")
    raise PipelineError(
        f"{text!r} is no source. Write registry:<id>, pip:<package>==<version>, "
        "git+https://<host>/<path>@<tag>, or path:/<folder>"
    )


# --- running uv and git ------------------------------------------------------------------------


#: What uv and git see of the environment: the network's proxies and certificates, uv's own
#: settings, and what a process needs. Never the server's secrets (SECRET_KEY, the database's
#: password, OIDC client secrets), which an extension's build backend would see otherwise.
TOOL_ENV = re.compile(
    r"PATH|HOME|USER|LANG|LC_[A-Z]+|TZ|TMPDIR|UV_[A-Z0-9_]+|"
    r"(?i:https?_proxy|no_proxy|all_proxy)|SSL_CERT_FILE|SSL_CERT_DIR|"
    r"REQUESTS_CA_BUNDLE|GIT_SSL_CAINFO|GIT_SSL_CAPATH"
)


def tool_environment(environ):
    """The variables of ``environ`` that ``TOOL_ENV`` lets through."""
    return {name: value for name, value in environ.items() if TOOL_ENV.fullmatch(name)}


class Runner:
    """uv and git, as subprocesses. Each method raises ``PipelineError`` with the tool's own
    message when it fails."""

    def __init__(self, uv=None, git=None):
        self.uv_path = uv or shutil.which("uv")
        self.git_path = git or shutil.which("git")

    def _run(self, tool, args, cwd=None):
        if tool is None:
            raise PipelineError(
                f"{args[0]} isn't installed here: installing extensions needs uv and git"
            )
        env = {
            **tool_environment(os.environ),
            "UV_PYTHON_DOWNLOADS": "never",
            "UV_NO_CACHE": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
        try:
            done = subprocess.run(
                [tool, *args],
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise PipelineError(
                f"{Path(tool).name} {args[0]} took longer than {TIMEOUT_SECONDS} s"
            ) from None
        if done.returncode != 0:
            message = (done.stderr or done.stdout).strip()
            raise PipelineError(f"{Path(tool).name} {args[0]} failed: {message}")
        return done.stdout

    def make_venv(self, path):
        self._run(
            self.uv_path, ["venv", "--quiet", "--python", sys.executable, str(path)]
        )

    def install(self, venv, requirements_file):
        """Install exactly the pinned, hashed lines of ``requirements_file``."""
        self._run(
            self.uv_path,
            [
                "pip",
                "install",
                "--quiet",
                "--python",
                str(Path(venv) / "bin" / "python"),
                "--no-deps",
                "--require-hashes",
                "--only-binary",
                ":all:",
                "-r",
                str(requirements_file),
            ],
        )

    def compile(self, requirements_file, constraints_file, *, no_deps=False):
        """The pinned, hashed requirement lines that ``requirements_file`` resolves to."""
        args = [
            "pip",
            "compile",
            "--quiet",
            "--python",
            sys.executable,
            "--only-binary",
            ":all:",
            "--generate-hashes",
            "--no-header",
            "--no-annotate",
            "-c",
            str(constraints_file),
            str(requirements_file),
        ]
        if no_deps:
            args.insert(2, "--no-deps")
        return self._run(self.uv_path, args)

    def build_wheel(self, folder, out_dir, build_constraints):
        """Build ``folder`` into a wheel in ``out_dir``, with exactly the build dependencies
        of ``build_constraints`` (pinned, with hashes)."""
        self._run(
            self.uv_path,
            [
                "build",
                "--quiet",
                "--wheel",
                "--build-constraints",
                str(build_constraints),
                "--require-build-hashes",
                "--out-dir",
                str(out_dir),
                str(folder),
            ],
        )

    def clone(self, url, ref, dest, address=None):
        """Clone ``url`` at ``ref`` into ``dest``: the commit it is at. With ``address`` (an
        install from the management UI) git connects only to that address, over https only,
        and follows no redirect: the address was checked to be public before."""
        options = ["-c", "protocol.allow=never", "-c", "protocol.https.allow=always"]
        if address is not None:
            host = urlsplit(url).hostname
            pinned = f"[{address}]" if ":" in address else address
            options += [
                "-c",
                "http.followRedirects=false",
                "-c",
                f"http.curloptResolve={host}:443:{pinned}",
            ]
        if COMMIT.fullmatch(ref):
            self._run(
                self.git_path, [*options, "clone", "--quiet", "--", url, str(dest)]
            )
            self._run(self.git_path, ["checkout", "--quiet", ref], cwd=dest)
        else:
            self._run(
                self.git_path,
                [
                    *options,
                    "clone",
                    "--quiet",
                    "--depth",
                    "1",
                    "--branch",
                    ref,
                    "--",
                    url,
                    str(dest),
                ],
            )
        return self._run(self.git_path, ["rev-parse", "HEAD"], cwd=dest).strip()

    def probe(self, site_packages, app):
        """Whether the Python of the core finds the module ``app`` with ``site_packages`` after
        its own: ``PipelineError`` if not. A separate process, so nothing of it stays here."""
        script = (
            "import sys, importlib.util; sys.path.append(sys.argv[1]); "
            "sys.exit(0 if importlib.util.find_spec(sys.argv[2]) else 3)"
        )
        try:
            done = subprocess.run(
                [sys.executable, "-I", "-c", script, str(site_packages), app],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise PipelineError(f"importing {app} took longer than 120 s") from None
        if done.returncode == 3:
            raise PipelineError(f"the installed package has no module {app}")
        if done.returncode != 0:
            raise PipelineError(f"{app} can't be imported: {done.stderr.strip()}")


# --- requirement files -------------------------------------------------------------------------


def requirement_lines(text):
    """The requirements of a requirements file's ``text``, one per entry: continuation lines
    joined, comments and blank lines dropped."""
    lines, current = [], ""
    for raw in text.splitlines():
        line = (
            raw.split(" #", 1)[0].rstrip() if not raw.lstrip().startswith("#") else ""
        )
        if line.endswith("\\"):
            current += line[:-1].strip() + " "
            continue
        current += line.strip()
        if current.strip():
            lines.append(" ".join(current.split()))
        current = ""
    if current.strip():
        lines.append(" ".join(current.split()))
    return lines


def check_line(line):
    """``line`` if it is one pinned requirement with a hash, else ``PipelineError``. uv reads
    options in a requirements file too, so a line of a changed lock that starts with ``-``
    (``--extra-index-url …``) or holds a line break never reaches one."""
    if (
        not isinstance(line, str)
        or "\n" in line
        or "\r" in line
        or line.lstrip().startswith("-")
        or " --hash=sha256:" not in line
    ):
        raise PipelineError(f"{line!r} is no pinned requirement with a hash")
    return line


def requirement_name(line):
    """The canonical name of a pinned line such as ``name==1.0 --hash=…``."""
    head = line.split(" --hash", 1)[0].split(" @ ", 1)[0]
    head = re.split(r"[=<>!~;\[ ]", head, maxsplit=1)[0]
    return canonicalize_name(head)


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- the core ----------------------------------------------------------------------------------


def core_packages(exclude=()):
    """``{canonical name: version}`` of the distributions the core's Python sees, without those
    in the folders ``exclude`` (the extensions' venvs)."""
    excluded = [str(Path(folder)) for folder in exclude]
    found = {}
    for dist in metadata.distributions():
        location = str(getattr(dist, "_path", ""))
        if any(location.startswith(folder) for folder in excluded):
            continue
        name = dist.metadata.get("Name")
        if name:
            found.setdefault(canonicalize_name(name), dist.version)
    return found


# --- metadata of installed wheels ---------------------------------------------------------------


def installed_distribution(site_packages, name):
    """The distribution ``name`` in ``site_packages``, read from its ``.dist-info`` folder each
    time. Not ``metadata.distributions(path=…)``: it caches a folder's listing by the folder's
    mtime, and two installs within one tick of the file system's clock leave the mtime as it
    was, so the second package wouldn't be seen (a flaky test on CI)."""
    for info in sorted(Path(site_packages).glob("*.dist-info")):
        dist = metadata.PathDistribution(info)
        if canonicalize_name(dist.metadata.get("Name", "") or "") == name:
            return dist
    raise PipelineError(f"{name} isn't in the venv after its install")


def announced_app(dist):
    """The Django app ``dist`` announces in ``ENTRY_POINT_GROUP``, or None."""
    points = [point for point in dist.entry_points if point.group == ENTRY_POINT_GROUP]
    if len(points) == 1:
        module = points[0].value.split(":", 1)[0].strip()
        if APP.fullmatch(module):
            return module
    return None


def dependencies(dist, core, extension_names):
    """The requirements of ``dist`` that need resolving: those that apply here, without the
    ones the core's packages or another extension satisfy. ``PipelineError`` when the core has
    a package in a version the requirement excludes: an extension never brings a second
    Django."""
    name_of = dist.metadata["Name"]
    needs = []
    for text in dist.requires or ():
        try:
            requirement = Requirement(text)
        except InvalidRequirement:
            raise PipelineError(
                f"{name_of} requires {text!r}, which isn't readable"
            ) from None
        if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
            continue
        if requirement.url:
            raise PipelineError(f"{name_of} requires {text!r}: a URL can't be pinned")
        name = canonicalize_name(requirement.name)
        if name in core:
            try:
                version = Version(core[name])
            except InvalidVersion:
                version = None
            if version is not None and not requirement.specifier.contains(
                version, prereleases=True
            ):
                raise PipelineError(
                    f"{name_of} needs {requirement}, this server has "
                    f"{requirement.name} {core[name]}"
                )
            if not requirement.extras:
                continue
        if name in extension_names:
            continue
        needs.append(str(requirement))
    return needs


# --- the pipeline -------------------------------------------------------------------------------


@dataclass
class Built:
    """One build of the venv: per app, the ``distribution``, ``version`` and announced ``app``
    module; the dependency pins; and the apps refused, with why."""

    entries: dict
    packages: list
    refused: dict


class Pipeline:
    """The install, removal and rebuild of the extensions in ``data_dir/extensions``."""

    def __init__(self, data_dir, runner=None, vet=None):
        self.data_dir = Path(data_dir)
        self.runner = runner or Runner()
        #: Called with each new pinned entry before it is installed, raises ``PipelineError``
        #: to refuse it: ``registry.vet``, which refuses blocked wheels.
        self.vet = vet

    @property
    def venv(self):
        return lockfile.venv_dir(self.data_dir)

    @property
    def wheels(self):
        return lockfile.wheels_dir(self.data_dir)

    def _scratch(self):
        """A new working folder next to the venv, so the swap is a rename on one file system."""
        folder = lockfile.extensions_dir(self.data_dir)
        folder.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=".work-", dir=folder))

    # --- a source to a pin

    def pin(self, source, scratch, address=None):
        """The lock fields of ``source``: ``requirement`` (pip) or ``wheel`` with ``sha256``,
        and ``resolved``, what the source was at. ``address``: the only address a git source
        may be cloned from (``Runner.clone``)."""
        if source.kind == "registry":
            return self.registry_pin(source)
        if source.kind == "pip":
            requirements = scratch / "pin.in"
            requirements.write_text(source.requirement + "\n", encoding="utf-8")
            constraints = scratch / "none.txt"
            constraints.write_text("", encoding="utf-8")
            lines = requirement_lines(
                self.runner.compile(requirements, constraints, no_deps=True)
            )
            if len(lines) != 1 or " --hash=" not in lines[0]:
                raise PipelineError(f"{source.text} resolves to no single wheel")
            return {
                "requirement": lines[0],
                "resolved": {"type": "pip", "pin": lines[0].split(" ", 1)[0]},
            }
        if source.kind == "git":
            checkout = scratch / "checkout"
            commit = self.runner.clone(
                source.url, source.ref, checkout, address=address
            )
            folder = checkout
            resolved = {
                "type": "git",
                "url": source.url,
                "ref": source.ref,
                "commit": commit,
            }
        else:
            if not Path(source.path).is_dir():
                raise PipelineError(f"{source.path} is no folder")
            # A copy: a build backend writes into the folder it builds (setuptools' egg-info),
            # and the operator's folder may be read-only.
            folder = scratch / "checkout"
            shutil.copytree(
                source.path,
                folder,
                symlinks=True,
                ignore=shutil.ignore_patterns(
                    ".git", "__pycache__", "*.egg-info", "build"
                ),
            )
            resolved = {"type": "path", "path": source.path}
        build = self.build_pins(folder, scratch)
        constraints = scratch / "build-constraints.txt"
        constraints.write_text("\n".join(build) + "\n", encoding="utf-8")
        out = scratch / "dist"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        self.runner.build_wheel(folder, out, constraints)
        built = sorted(out.glob("*.whl"))
        if len(built) != 1:
            raise PipelineError(
                f"building {source.text} gave {len(built)} wheels, not one"
            )
        # One folder per content: a wheel rebuilt under the same name never replaces the one
        # the lock has.
        sha256 = sha256_of(built[0])
        folder = self.wheels / sha256
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(built[0], folder / built[0].name)
        return {
            "wheel": f"{sha256}/{built[0].name}",
            "sha256": sha256,
            "resolved": resolved,
            "build": build,
        }

    def registry_pin(self, source):
        """The wheel of a ``registry:`` source in ``wheels/<sha256>/``, downloaded unless it is
        there already. ``resolved`` keeps the listing's id, version and package, which the
        installed wheel must match (``registry.check_inspected``), and ``warnings``, a yanked
        version's."""
        from taflor_server.standalone.ext_install import registry

        release = registry.resolve(source.requirement, source.ref or None)
        name = release.url.rsplit("/", 1)[-1]
        folder = self.wheels / release.sha256
        folder.mkdir(parents=True, exist_ok=True)
        wheel = folder / name
        if not (wheel.is_file() and sha256_of(wheel) == release.sha256):
            registry.download(release, wheel)
        return {
            "wheel": f"{release.sha256}/{name}",
            "sha256": release.sha256,
            "resolved": {
                "type": "registry",
                "id": release.id,
                "version": release.version,
                "package": release.package,
                "url": release.url,
                **({"warnings": list(release.warnings)} if release.warnings else {}),
            },
        }

    def check_pinned(self, entry):
        """``vet`` the pinned ``entry``, if set."""
        if self.vet is not None:
            self.vet(entry)

    @staticmethod
    def check_inspected(entry, distribution, version):
        """A ``registry:`` entry's wheel must be what the listing says."""
        resolved = entry.get("resolved") or {}
        if resolved.get("type") == "registry":
            from taflor_server.standalone.ext_install import registry

            registry.check_inspected(resolved, distribution, version)

    def build_pins(self, folder, scratch):
        """The build dependencies of the project in ``folder``, pinned with hashes, as wheels
        only: ``[build-system] requires`` of its pyproject.toml, else setuptools (PEP 517's
        default). A backend that asks for more while it builds fails the build."""
        try:
            project = tomllib.loads(
                (folder / "pyproject.toml").read_text(encoding="utf-8")
            )
        except FileNotFoundError:
            project = {}
        except (OSError, ValueError) as error:
            raise PipelineError(f"its pyproject.toml can't be read: {error}") from None
        requires = (project.get("build-system") or {}).get(
            "requires", DEFAULT_BUILD_REQUIRES
        )
        if not isinstance(requires, list) or not all(
            isinstance(r, str) for r in requires
        ):
            raise PipelineError(
                "[build-system] requires of its pyproject.toml isn't a list"
            )
        for text in requires:
            try:
                requirement = Requirement(text)
            except InvalidRequirement:
                raise PipelineError(
                    f"its build requirement {text!r} isn't readable"
                ) from None
            if requirement.url:
                raise PipelineError(f"its build requirement {text!r} is a URL")
        wanted = scratch / "build.in"
        wanted.write_text("".join(f"{text}\n" for text in requires), encoding="utf-8")
        none = scratch / "build-none.txt"
        none.write_text("", encoding="utf-8")
        lines = requirement_lines(self.runner.compile(wanted, none))
        for line in lines:
            check_line(line)
        return lines

    def pinned_line(self, entry):
        """The hashed requirement line that installs ``entry``'s own wheel."""
        if entry.get("requirement"):
            return check_line(entry["requirement"])
        if not WHEEL_PATH.fullmatch(str(entry.get("wheel", ""))):
            raise PipelineError(f"{entry.get('wheel')!r} is no wheel of wheels/")
        if not SHA256.fullmatch(str(entry.get("sha256", ""))):
            raise PipelineError(f"{entry.get('sha256')!r} is no SHA-256 hash")
        wheel = self.wheels / entry["wheel"]
        if not wheel.is_file():
            raise PipelineError(f"the wheel {wheel} is missing")
        name = canonicalize_name(wheel.name.split("-", 1)[0])
        return f"{name} @ {wheel.as_uri()} --hash=sha256:{entry['sha256']}"

    def _install_lines(self, venv, lines, name):
        for line in lines:
            check_line(line)
        requirements = venv.parent / f"{name}.txt"
        requirements.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.runner.install(venv, requirements)

    def inspect(self, entry, scratch):
        """``(distribution, version, announced app)`` of ``entry``'s wheel, from a venv of its
        own."""
        venv = scratch / "inspect"
        shutil.rmtree(venv, ignore_errors=True)
        self.runner.make_venv(venv)
        line = self.pinned_line(entry)
        self._install_lines(venv, [line], "inspect")
        dist = installed_distribution(
            lockfile.site_packages(venv), requirement_name(line)
        )
        found = (dist.metadata["Name"], dist.version, announced_app(dist))
        shutil.rmtree(venv, ignore_errors=True)
        return found

    # --- building a venv

    def build(self, entries, scratch, *, packages=None):
        """Build a venv in ``scratch/venv`` with ``entries`` (``{app: lock entry}``).
        ``packages``: the dependency pins to install as they are (a reinstall of the lock);
        None resolves them anew under the core of this process. An entry whose wheel doesn't
        install or whose requirements don't fit the core is refused, and the others still go
        in. ``PipelineError`` when the dependencies of the rest can't be resolved together."""
        core = core_packages(exclude=[lockfile.extensions_dir(self.data_dir), scratch])
        venv = scratch / "venv"
        found, refused, dists = {}, {}, {}
        self.runner.make_venv(venv)
        site_packages = lockfile.site_packages(venv)
        for app, entry in entries.items():
            try:
                line = self.pinned_line(entry)
                self._install_lines(venv, [line], "own")
                dist = installed_distribution(site_packages, requirement_name(line))
            except PipelineError as error:
                refused[app] = str(error)
                continue
            dists[app] = dist
            found[app] = {
                "distribution": dist.metadata["Name"],
                "version": dist.version,
                "app": announced_app(dist),
            }
        if packages is None:
            names = {
                canonicalize_name(entry["distribution"]) for entry in found.values()
            }
            wanted = {}
            for app, dist in dists.items():
                try:
                    wanted[app] = dependencies(dist, core, names)
                except PipelineError as error:
                    refused[app] = str(error)
            packages = self.resolve(wanted, core, scratch, refused)
        if any(app in found for app in refused):
            # A refused wheel is in the venv already: build it again without.
            shutil.rmtree(venv)
            self.runner.make_venv(venv)
            lines = [
                self.pinned_line(entry)
                for app, entry in entries.items()
                if app in found and app not in refused
            ]
            if lines:
                self._install_lines(venv, lines, "own")
        if packages:
            self._install_lines(venv, packages, "packages")
        accepted = {app: info for app, info in found.items() if app not in refused}
        return Built(accepted, list(packages), refused)

    def resolve(self, wanted, core, scratch, refused):
        """The pinned, hashed dependency lines of every app in ``wanted`` together, without the
        core's packages, with the core's versions as constraints. When they can't be resolved
        together, each app is tried alone, and those that fail alone go to ``refused``."""
        constraints = scratch / "constraints.txt"
        constraints.write_text(
            "".join(f"{name}=={version}\n" for name, version in sorted(core.items())),
            encoding="utf-8",
        )

        def compile_(lines, name):
            if not lines:
                return []
            requirements = scratch / f"{name}.in"
            requirements.write_text("\n".join(lines) + "\n", encoding="utf-8")
            pins = requirement_lines(self.runner.compile(requirements, constraints))
            return [line for line in pins if requirement_name(line) not in core]

        def together(apps):
            return sorted({line for app in apps for line in wanted[app]})

        try:
            return compile_(together(wanted), "all")
        except PipelineError as failure:
            if len(wanted) < 2:
                for app in wanted:
                    refused[app] = f"its dependencies don't fit this server: {failure}"
                return []
            for app in wanted:
                try:
                    compile_(together([app]), f"alone-{len(refused)}")
                except PipelineError as error:
                    refused[app] = f"its dependencies don't fit this server: {error}"
            rest = [app for app in wanted if app not in refused]
            try:
                return compile_(together(rest), "rest")
            except PipelineError:
                raise PipelineError(
                    f"the extensions' dependencies don't fit together: {failure}"
                ) from None

    def swap(self, scratch, lock):
        """Make the venv built in ``scratch`` the current one, with its marker: it moves to
        ``venvs/`` and the ``venv`` link points at it in one rename. A running server keeps
        the venv it started with (``lockfile.use_venv``)."""
        new = scratch / "venv"
        marker = {**lockfile.built_for(), "lock": lockfile.content_hash(lock)}
        (new / "taflor.json").write_text(
            json.dumps(marker, indent=2) + "\n", encoding="utf-8"
        )
        (new / lockfile.IN_USE).touch()
        venvs = lockfile.venvs_dir(self.data_dir)
        venvs.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        target = Path(tempfile.mkdtemp(prefix=f"{stamp}-", dir=venvs))
        os.replace(new, target)
        self.unlink_venv()
        link = self.venv.with_name(".venv.new")
        link.unlink(missing_ok=True)
        link.symlink_to(Path("venvs") / target.name)
        os.replace(link, self.venv)
        lockfile.prune_venvs(self.data_dir)

    def unlink_venv(self):
        """Take a ``venv`` folder of an earlier release out of the way, which is a folder and
        not the link: into ``venvs/``, where ``prune_venvs`` deletes it."""
        if self.venv.is_dir() and not self.venv.is_symlink():
            venvs = lockfile.venvs_dir(self.data_dir)
            venvs.mkdir(parents=True, exist_ok=True)
            os.replace(self.venv, Path(tempfile.mkdtemp(prefix="earlier-", dir=venvs)))

    def _finish(self, scratch, lock, built):
        """Mark what ``built`` refused as incompatible, swap the venv in, write the lock and
        delete the wheels it no longer uses. Returns the lock."""
        extensions = {}
        for app, entry in lock["extensions"].items():
            if app in built.refused:
                entry = {
                    **entry,
                    "status": lockfile.INCOMPATIBLE,
                    "detail": built.refused[app],
                }
            extensions[app] = entry
        lock = {
            **lock,
            "format": lockfile.LOCK_FORMAT,
            "extensions": extensions,
            "packages": built.packages,
            "built_for": lockfile.built_for(),
        }
        self.swap(scratch, lock)
        lockfile.write_lock(self.data_dir, lock)
        self.prune_wheels(lock)
        return lock

    def prune_wheels(self, lock):
        """Delete the built wheels no entry of ``lock`` uses."""
        used = {
            str(entry.get("wheel", "")).split("/", 1)[0]
            for entry in lock["extensions"].values()
        }
        if self.wheels.is_dir():
            for folder in self.wheels.iterdir():
                if folder.name not in used:
                    shutil.rmtree(folder, ignore_errors=True)

    @staticmethod
    def _buildable(lock):
        return {
            app: entry
            for app, entry in lock["extensions"].items()
            if not lockfile.left_out(entry)
        }

    # --- the operations

    @contextmanager
    def locked(self):
        """Hold the lock of ``extensions/``: one install, removal or sync at a time.
        ``PipelineError`` when another one runs."""
        folder = lockfile.extensions_dir(self.data_dir)
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / ".pipeline.lock", "a") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise PipelineError(
                    "another taflor extension command is running: try again when it is done"
                ) from None
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)

    def install(self, source_text, **options):
        """``_install`` under the lock."""
        with self.locked():
            return self._install(source_text, **options)

    def remove(self, app):
        """``_remove`` under the lock."""
        with self.locked():
            return self._remove(app)

    def sync(self, config_sources):
        """``_sync`` under the lock. Then the venvs that only stopped servers held go: a sync
        runs before every start, so they don't wait for the next install."""
        with self.locked():
            said = self._sync(config_sources)
            lockfile.prune_venvs(self.data_dir)
            return said

    def _install(
        self, source_text, *, app=None, installed_by="", taken=(), address=None
    ):
        """Install the extension of ``source_text`` next to those the lock has, resolving the
        dependencies of all of them anew. ``app`` names its Django app when the package doesn't
        announce it. ``taken``: the apps ``taflor.toml`` sets, which the UI can't replace.
        ``address``: see ``pin``. Returns ``(app, entry)``; ``PipelineError`` refuses the
        install and changes nothing."""
        source = parse_source(source_text)
        if app is not None and not APP.fullmatch(app):
            raise PipelineError(f"{app!r} is no Python module path")
        lock = lockfile.read_lock(self.data_dir)
        scratch = self._scratch()
        try:
            entry = {
                "origin": lockfile.ORIGIN_UI,
                "source": source.text,
                **self.pin(source, scratch, address=address),
            }
            self.check_pinned(entry)
            distribution, version, announced = self.inspect(entry, scratch)
            self.check_inspected(entry, distribution, version)
            module = app or announced
            if not module:
                raise PipelineError(
                    f"{distribution} names no Django app in the entry-point group "
                    f"{ENTRY_POINT_GROUP}. Name it with --app <module>."
                )
            current = lock["extensions"].get(module)
            if module in taken or (
                current and current.get("origin") == lockfile.ORIGIN_OPERATOR
            ):
                raise PipelineError(
                    f"taflor.toml installs {module}: change it in [extensions] there"
                )
            for other, other_entry in lock["extensions"].items():
                if other != module and canonicalize_name(
                    other_entry.get("distribution", "")
                ) == canonicalize_name(distribution):
                    raise PipelineError(
                        f"{distribution} is installed as {other} already: remove that first"
                    )
            entry.update(
                distribution=distribution,
                version=version,
                status=lockfile.INSTALLED,
                detail="",
                installed_by=installed_by,
                installed_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            entries = {
                name: value
                for name, value in self._buildable(lock).items()
                if name != module
            }
            entries[module] = entry
            built = self.build(entries, scratch)
            if module in built.refused:
                raise PipelineError(built.refused[module])
            self.runner.probe(lockfile.site_packages(scratch / "venv"), module)
            extensions = {
                name: value
                for name, value in lock["extensions"].items()
                if name != module
            }
            extensions[module] = entry
            self._finish(scratch, {**lock, "extensions": extensions}, built)
            return module, entry
        except BaseException:
            self.prune_wheels(lockfile.read_lock(self.data_dir))
            raise
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def _remove(self, app):
        """Take ``app`` out of the lock and build the venv without it. Its tables must be gone
        before (``taflor extension remove`` does that). Returns its entry."""
        lock = lockfile.read_lock(self.data_dir)
        entry = lock["extensions"].get(app)
        if entry is None:
            raise PipelineError(f"{app} isn't installed (taflor extension list)")
        if entry.get("origin") == lockfile.ORIGIN_OPERATOR:
            raise PipelineError(
                f"taflor.toml installs {app}: take it out of [extensions] there"
            )
        extensions = {name: e for name, e in lock["extensions"].items() if name != app}
        self.rebuild({**lock, "extensions": extensions})
        return entry

    def rebuild(self, lock, *, reuse=False):
        """Build the venv for ``lock`` and write the lock (the caller holds ``locked``). ``reuse`` installs the lock's
        dependency pins as they are, else they are resolved anew. An extension that no longer
        fits is marked incompatible with the reason, and the rest goes in without it. Returns
        ``(lock, refused)``."""
        scratch = self._scratch()
        try:
            built = self.build(
                self._buildable(lock),
                scratch,
                packages=list(lock.get("packages", [])) if reuse else None,
            )
            return self._finish(scratch, lock, built), built.refused
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def _sync(self, config_sources):
        """Bring the venv in line with ``[extensions.sources]`` of taflor.toml and the lock, at
        the start (the image's entrypoint) or after an update:

        - a source the file names and the lock lacks is installed, one it no longer names (or
          names differently) goes
        - a missing venv is installed again from the lock, with its pins as they are
        - after a Python or Taflor update the dependencies are resolved anew under the new
          core, and an extension that was incompatible is tried again. One that doesn't fit is
          marked incompatible with the reason, and the rest goes in

        Returns lines for the log. Never raises for an extension: the server starts anyway."""
        lock = lockfile.read_lock(self.data_dir)
        said = []
        extensions = dict(lock["extensions"])
        changed = False
        for name, entry in list(extensions.items()):
            if entry.get("origin") == lockfile.ORIGIN_OPERATOR and (
                config_sources.get(name) != entry.get("source")
            ):
                del extensions[name]
                changed = True
                said.append(
                    f"{name}: taflor.toml no longer installs {entry.get('source')}"
                )
        scratch = self._scratch()
        try:
            for name, text in config_sources.items():
                current = extensions.get(name)
                if current and current.get("origin") == lockfile.ORIGIN_OPERATOR:
                    continue
                try:
                    source = parse_source(text)
                    entry = {
                        "origin": lockfile.ORIGIN_OPERATOR,
                        "source": source.text,
                        **self.pin(source, scratch),
                    }
                    self.check_pinned(entry)
                    distribution, version, _announced = self.inspect(entry, scratch)
                    self.check_inspected(entry, distribution, version)
                except PipelineError as error:
                    said.append(
                        f"{name}: {source_text_of(text)} can't be installed: {error}"
                    )
                    continue
                entry.update(
                    distribution=distribution,
                    version=version,
                    status=lockfile.INSTALLED,
                    detail="",
                    installed_by="taflor.toml",
                    installed_at=datetime.now(UTC).isoformat(timespec="seconds"),
                )
                if current:
                    said.append(f"{name}: taflor.toml installs it now, not the UI")
                extensions[name] = entry
                changed = True
                said.append(f"{name}: installing {source.text} from taflor.toml")
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        updated = bool(extensions) and lock.get("built_for") != lockfile.built_for()
        if updated:
            for name, entry in extensions.items():
                if entry.get("status") == lockfile.INCOMPATIBLE:
                    extensions[name] = {
                        **entry,
                        "status": lockfile.INSTALLED,
                        "detail": "",
                    }
        lock = {**lock, "extensions": extensions}
        if not extensions:
            if changed:
                lockfile.write_lock(self.data_dir, {**lock, "packages": []})
            if self.venv.exists() or self.venv.is_symlink():
                self.unlink_venv()
                self.venv.unlink(missing_ok=True)
                lockfile.prune_venvs(self.data_dir)
                said.append("no extensions are installed: removed their venv")
            return said
        if not changed and not updated and lockfile.venv_fits(self.data_dir, lock):
            return said
        try:
            lock, refused = self.rebuild(lock, reuse=not changed and not updated)
        except PipelineError as error:
            said.append(
                f"the extensions' venv can't be built, none of them load: {error}"
            )
            return said
        versions = lockfile.built_for()
        said.append(
            f"built the extensions' venv for Python {versions['python']} and Taflor "
            f"{versions['core']}"
        )
        for name, reason in refused.items():
            said.append(f"{name} is incompatible and stays out: {reason}")
        return said


def source_text_of(text):
    return text if isinstance(text, str) else repr(text)
