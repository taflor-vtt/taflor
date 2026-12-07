"""Plugin archives for the install tests, built in memory: no zip is
checked in."""

import io
import json
import stat
import zipfile

MANIFEST = "table-plugin.json"


def manifest(**fields):
    """A valid content plugin's manifest, with ``fields`` changed (None
    removes a field)."""
    data = {
        "manifestVersion": 2,
        "id": "moss",
        "version": "1.0.0",
        "kind": "content",
        "title": {"en": "Moss"},
    }
    data.update(fields)
    return {key: value for key, value in data.items() if value is not None}


def plugin(files=None, **fields):
    """``{path: bytes}`` of a plugin: its manifest (``manifest(**fields)``)
    and ``files`` (texts are encoded, dicts and lists dumped as JSON)."""
    result = {MANIFEST: json.dumps(manifest(**fields)).encode()}
    for path, content in (files or {}).items():
        result[path] = encode(content)
    return result


def encode(content):
    if isinstance(content, bytes):
        return content
    if isinstance(content, str):
        return content.encode()
    return json.dumps(content).encode()


#: The time stamp of every entry ``zipped`` writes: the same files give the same bytes, as
#: a reinstall of a removed version needs (``RemovedPluginVersion``), in any second.
ENTRY_TIME = (2026, 1, 1, 0, 0, 0)


def zipped(files, top=None, compression=zipfile.ZIP_DEFLATED):
    """A zip of ``{path: bytes}``, below the folder ``top`` if given. The same files give
    the same bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for path, content in files.items():
            info = zipfile.ZipInfo(f"{top}/{path}" if top else path, ENTRY_TIME)
            info.external_attr = 0o600 << 16
            archive.writestr(info, encode(content), compress_type=compression)
    return buffer.getvalue()


def entry(name, content=b"", mode=None, compression=zipfile.ZIP_STORED):
    """A ``ZipInfo`` and its content for ``raw_zip``; ``mode`` sets the Unix
    file type and permissions (a symlink, a device)."""
    info = zipfile.ZipInfo(name)
    info.compress_type = compression
    if mode is not None:
        info.external_attr = mode << 16
    return info, encode(content)


def raw_zip(*entries):
    """A zip of ``entry(...)`` values as given: duplicates, odd names and
    file types included."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for info, content in entries:
            archive.writestr(info, content)
    return buffer.getvalue()


def plugin_zip(files=None, *extra, **fields):
    """A zip of ``plugin(files, **fields)`` plus the raw ``extra`` entries."""
    return raw_zip(
        *(entry(path, content) for path, content in plugin(files, **fields).items()),
        *extra,
    )


def with_flag(data, name, bits):
    """``data`` with the general purpose ``bits`` set on the entry ``name``,
    in its local header and its central directory record: ``zipfile``
    writes its own flags, so an encrypted entry is made this way."""
    data = bytearray(data)
    encoded = name.encode()
    for signature, flag_at, name_at in ((b"PK\x03\x04", 6, 30), (b"PK\x01\x02", 8, 46)):
        start = 0
        while (start := data.find(signature, start)) >= 0:
            if data[start + name_at : start + name_at + len(encoded)] == encoded:
                flags = int.from_bytes(
                    data[start + flag_at : start + flag_at + 2], "little"
                )
                data[start + flag_at : start + flag_at + 2] = (flags | bits).to_bytes(
                    2, "little"
                )
            start += 4
    return bytes(data)


SYMLINK = stat.S_IFLNK | 0o777
DEVICE = stat.S_IFCHR | 0o666
