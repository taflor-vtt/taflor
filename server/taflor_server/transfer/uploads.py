"""The upload of a game archive: into the data directory, and stopped at the import limit while
it streams in (SPEC §11.4), not after it is saved.

Django keeps a large upload in ``FILE_UPLOAD_TEMP_DIR``, the system's temporary folder, which
may be memory, and would take the whole body before a view could look at its size.
``ArchiveUploadHandler`` writes the file into ``export.work_dir`` instead and stops the upload
once it passes ``limit`` bytes: ``too_large`` says so afterwards, and the partial file is gone.
Django reads no more of the body then (``StopUpload(connection_reset=True)``). The form's
CSRF token comes before the file, so the view can still answer with the reason.
A view puts it first in ``request.upload_handlers`` before anything reads the request's body,
so it is ``csrf_exempt`` and checks the token itself (``csrf_protect`` on an inner view).
"""

import os
import tempfile

from django.core.files.uploadedfile import UploadedFile
from django.core.files.uploadhandler import FileUploadHandler, StopUpload

from taflor_server.transfer import export


class ArchiveFile(UploadedFile):
    """An uploaded archive in the data directory: ``temporary_file_path`` names it."""

    def __init__(self, file, name, size):
        super().__init__(file, name, "application/zip", size, None)

    def temporary_file_path(self):
        return self.file.name

    def close(self):
        try:
            return self.file.close()
        except FileNotFoundError:
            pass


class ArchiveUploadHandler(FileUploadHandler):
    """Every uploaded file of the request into the data directory, at most ``limit`` bytes
    together. The view keeps (or removes) the files it gets."""

    def __init__(self, request, limit):
        super().__init__(request)
        self.limit = limit
        self.received = 0
        self.too_large = False
        self._file = None
        #: Every archive this request left in the data directory, for the view to clean up.
        self.paths = []

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        self._file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - kept past this call
            dir=export.work_dir(), prefix="import-", suffix=".zip", delete=False
        )
        self.paths.append(self._file.name)

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > self.limit:
            self.too_large = True
            self._discard()
            raise StopUpload(connection_reset=True)
        self._file.write(raw_data)

    def file_complete(self, file_size):
        self._file.flush()
        self._file.seek(0)
        found = ArchiveFile(self._file, self.file_name, file_size)
        self._file = None
        return found

    def upload_interrupted(self):
        self._discard()

    def _discard(self):
        if self._file is not None:
            name = self._file.name
            self._file.close()
            os.unlink(name)
            self._file = None
