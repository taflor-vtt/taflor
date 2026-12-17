"""Files sent compressed (SPEC §10.8): one gzip copy per file, made once and kept.

Only files that are the same for everyone who may read them: the installed plugins' text files
(``installs.serve``) and, on the standalone instance, the static files
(``standalone.static``). Never a page or an answer of the API: what mixes a secret, such as a
CSRF token, with something a person sent would tell the secret by its compressed length (BREACH).
"""

import gzip
import os
import shutil
import tempfile

#: Smaller files stay as they are: the packets are the same, and the header costs more.
MIN_SIZE = 500
#: Larger ones too: the request that makes the copy would wait for seconds.
MAX_SIZE = 5 * 1024 * 1024
#: Level 9 takes about twice as long for some files and gains next to nothing.
LEVEL = 6


def accepts(header, encoding):
    """Whether an ``Accept-Encoding`` header allows ``encoding`` by name. ``*`` doesn't count:
    whoever sends only that gets the file as it is, which is always right."""
    for part in (header or "").split(","):
        name, *parameters = (piece.strip().lower() for piece in part.split(";"))
        if name != encoding:
            continue
        for parameter in parameters:
            key, _, value = parameter.partition("=")
            if key.strip() == "q":
                try:
                    return float(value) > 0
                except ValueError:
                    return False
        return True
    return False


def may_shrink(size):
    """Whether a file of ``size`` bytes gets a copy."""
    return MIN_SIZE <= size <= MAX_SIZE


def gzip_copy(source, copy):
    """``copy``, the gzip copy of the file ``source`` (both ``Path``), made when it is missing
    or belongs to another state of the file: it carries the modification time of its source.
    None when it can't be written (a full disk, a read-only folder): the file goes out as it is.
    """
    stat = source.stat()
    try:
        if copy.stat().st_mtime_ns == stat.st_mtime_ns:
            return copy
    except OSError:
        pass
    temporary = None
    try:
        copy.parent.mkdir(parents=True, exist_ok=True)
        # Whole or not at all, also when two requests make it at once.
        descriptor, temporary = tempfile.mkstemp(dir=copy.parent, prefix=".")
        with os.fdopen(descriptor, "wb") as raw, source.open("rb") as content:
            with gzip.GzipFile(
                filename="", mode="wb", fileobj=raw, compresslevel=LEVEL, mtime=0
            ) as packed:
                shutil.copyfileobj(content, packed)
        os.utime(temporary, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        os.replace(temporary, copy)
    except OSError:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        return None
    return copy
