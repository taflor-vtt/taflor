"""The validator's own reads before taflor-server's limits: a size cap against zip bombs."""

import io
import json
import unittest
import zipfile

from registry_tools import validate


def archive(name, content):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr(name, content)
    return buffer.getvalue()


class MetadataCapTests(unittest.TestCase):
    def test_a_huge_metadata_is_not_read(self):
        data = archive("x-1.0.dist-info/METADATA", "Name: x\n" + " " * (validate.MAX_METADATA_BYTES + 1))
        self.assertLess(len(data), 100_000)
        result = validate.check_wheel(data)
        self.assertIn("METADATA is larger than", "\n".join(result.errors))

    def test_a_huge_manifest_is_not_read(self):
        manifest = json.dumps({"id": "x", "padding": " " * (validate.MAX_METADATA_BYTES + 1)})
        self.assertIsNone(validate._raw_manifest(archive("x-1.0.0/table-plugin.json", manifest)))


if __name__ == "__main__":
    unittest.main()
