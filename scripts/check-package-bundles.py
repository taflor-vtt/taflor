#!/usr/bin/env python3
"""Every code plugin in taflor-server's wheel and sdist in DIST has a fresh bundle: Taflor's
bundled plugins and the standalone host's own (``HOST_PLUGIN_DIRS``).

    scripts/check-package-bundles.py DIST

Run in the server's environment (``cd server && uv run python ../scripts/...``): it unpacks each
package and asks the server's own ``bundled.bundle_of`` about every bundled plugin with an entry,
so "fresh" means exactly what a host's server decides (SPEC §10.8 "Plugin bundles"). A plugin
without one would run from its source modules and raise W001 on every host. The release job and
the check's package unit run it after ``scripts/build-packages.sh`` built the packages.
"""

import os
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

#: The standalone host's plugin directories (its ``TABLE_HOST_PLUGIN_DIRS``), inside the package.
HOST_PLUGIN_DIRS = ("standalone/characters/table_plugins",)


def unpack(package, into):
    """``package`` (a wheel or an sdist) unpacked into ``into``; its ``taflor_server`` folder."""
    if package.suffix == ".whl":
        with zipfile.ZipFile(package) as archive:
            archive.extractall(into)
        return into / "taflor_server"
    with tarfile.open(package) as archive:
        archive.extractall(into, filter="data")
    (top,) = into.iterdir()
    return top / "taflor_server"


def problems(name, package_dir, bundled):
    """``(lines, count)``: what keeps a code plugin of ``package_dir`` (Taflor's
    and the standalone host's) from its bundle, and how many code plugins have a
    fresh one."""
    folders = [package_dir / "plugins", *(package_dir / d for d in HOST_PLUGIN_DIRS)]
    missing = [
        f"{name}: no taflor_server/{folder.relative_to(package_dir)}/"
        for folder in folders
        if not folder.is_dir()
    ]
    if missing:
        return missing, 0
    found = bundled.discover(*folders)
    lines, fresh = [], 0
    for plugin in found.plugins:
        if not plugin.entry:
            continue
        bundle, why_not = bundled.bundle_of(plugin)
        if bundle is None:
            lines.append(f"{name}: {plugin.id} would run from its sources: {why_not}")
        else:
            fresh += 1
    if not fresh and not lines:
        lines.append(f"{name}: no code plugins")
    return lines, fresh


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    dist = Path(argv[1])
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "taflor_server.testing.settings")
    import django

    django.setup()
    from taflor_server import bundled

    packages = sorted(dist.glob("taflor_server-*.whl")) + sorted(
        dist.glob("taflor_server-*.tar.gz")
    )
    kinds = {package.suffix for package in packages}
    errors = []
    if ".whl" not in kinds or ".gz" not in kinds:
        errors.append(f"{dist}: needs a taflor_server wheel and sdist, has {packages}")
    for package in packages:
        with tempfile.TemporaryDirectory() as scratch:
            lines, fresh = problems(
                package.name, unpack(package, Path(scratch)), bundled
            )
        errors += lines
        if not lines:
            print(f"{package.name}: {fresh} code plugins, each with a fresh bundle")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
