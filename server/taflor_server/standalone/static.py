"""The standalone instance's static files (SPEC §2.6, §10.8): WhiteNoise, which also sends the
gzip copies that ``collectstatic`` makes (``CompressedStaticFilesStorage`` in the settings).

WhiteNoise alone gives a file and its copy the same ETag, takes ``gzip;q=0`` for a yes and
answers a range whatever ``If-Range`` says, so a client could join parts of both. Here each of
the two is a file of its own, with its own ETag.
"""

import os

from whitenoise.middleware import WhiteNoiseMiddleware
from whitenoise.responders import StaticFile

from taflor_server.compression import accepts


class StaticFilesMiddleware(WhiteNoiseMiddleware):
    def get_static_file(self, path, url, stat_cache=None):
        found = super().get_static_file(path, url, stat_cache=stat_cache)
        stat = os.stat if stat_cache is None else stat_cache.__getitem__
        modified = stat(path).st_mtime
        variants = []
        for _pattern, variant_path, header_list in found.alternatives:
            headers = dict(header_list)
            encoding = headers.get("Content-Encoding")
            if encoding:
                # A copy has its file's time. Another one was left by another version's
                # collectstatic. (The file system may round it.)
                if abs(stat(variant_path).st_mtime - modified) >= 1:
                    continue
                if "ETag" in headers:
                    headers["ETag"] = f'{headers["ETag"][:-1]}-{encoding}"'
            file = StaticFile(variant_path, list(headers.items()), None, stat_cache)
            variants.append((encoding, file))
        return Variants(variants)


class Variants:
    """One static file and its compressed copies, the smallest first."""

    def __init__(self, variants):
        self.variants = variants

    def get_response(self, method, request_headers):
        accepted = request_headers.get("HTTP_ACCEPT_ENCODING")
        file = next(
            file
            for encoding, file in self.variants
            if encoding is None or accepts(accepted, encoding)
        )
        if_range = request_headers.get("HTTP_IF_RANGE")
        if if_range is not None and if_range != file.etag:
            # The client has a part of something else: it gets the whole file.
            request_headers = {
                key: value
                for key, value in request_headers.items()
                if key != "HTTP_RANGE"
            }
        return file.get_response(method, request_headers)
