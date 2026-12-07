"""RFC 6902 JSON Patch (``documents.patch``): the examples of the RFC's appendix A and the
store's own limits. The vectors are written here rather than taken from json-patch-tests,
so the repository carries no third-party test data."""

from django.test import SimpleTestCase

from taflor_server.documents import patch

MAX = 100
BYTES = 256 * 1024

# (document, patch, expected result, or None when the patch fails)
RFC_EXAMPLES = [
    # A.1 to A.16
    (
        {"foo": "bar"},
        [{"op": "add", "path": "/baz", "value": "qux"}],
        {"baz": "qux", "foo": "bar"},
    ),
    (
        {"foo": ["bar", "baz"]},
        [{"op": "add", "path": "/foo/1", "value": "qux"}],
        {"foo": ["bar", "qux", "baz"]},
    ),
    ({"baz": "qux", "foo": "bar"}, [{"op": "remove", "path": "/baz"}], {"foo": "bar"}),
    (
        {"foo": ["bar", "qux", "baz"]},
        [{"op": "remove", "path": "/foo/1"}],
        {"foo": ["bar", "baz"]},
    ),
    (
        {"baz": "qux", "foo": "bar"},
        [{"op": "replace", "path": "/baz", "value": "boo"}],
        {"baz": "boo", "foo": "bar"},
    ),
    (
        {"foo": {"bar": "baz", "waldo": "fred"}, "qux": {"corge": "grault"}},
        [{"op": "move", "from": "/foo/waldo", "path": "/qux/thud"}],
        {"foo": {"bar": "baz"}, "qux": {"corge": "grault", "thud": "fred"}},
    ),
    (
        {"foo": ["all", "grass", "cows", "eat"]},
        [{"op": "move", "from": "/foo/1", "path": "/foo/3"}],
        {"foo": ["all", "cows", "eat", "grass"]},
    ),
    (
        {"baz": "qux", "foo": ["a", 2, "c"]},
        [
            {"op": "test", "path": "/baz", "value": "qux"},
            {"op": "test", "path": "/foo/1", "value": 2},
        ],
        {"baz": "qux", "foo": ["a", 2, "c"]},
    ),
    ({"baz": "qux"}, [{"op": "test", "path": "/baz", "value": "bar"}], None),
    (
        {"foo": "bar"},
        [{"op": "add", "path": "/child", "value": {"grandchild": {}}}],
        {"foo": "bar", "child": {"grandchild": {}}},
    ),
    (
        {"foo": "bar"},
        [{"op": "add", "path": "/baz", "value": "qux", "xyz": 123}],
        {"foo": "bar", "baz": "qux"},
    ),
    ({"foo": "bar"}, [{"op": "add", "path": "/baz/bat", "value": "qux"}], None),
    (
        {"/": 9, "~1": 10},
        [{"op": "test", "path": "/~01", "value": 10}],
        {"/": 9, "~1": 10},
    ),
    ({"/": 9, "~1": 10}, [{"op": "test", "path": "/~01", "value": "10"}], None),
    (
        {"foo": ["bar"]},
        [{"op": "add", "path": "/foo/-", "value": ["abc", "def"]}],
        {"foo": ["bar", ["abc", "def"]]},
    ),
]

MORE = [
    # the whole value
    ({"a": 1}, [{"op": "replace", "path": "", "value": {"b": 2}}], {"b": 2}),
    ({"a": 1}, [{"op": "remove", "path": ""}], None),
    # array indexes
    ([1, 2], [{"op": "add", "path": "/2", "value": 3}], [1, 2, 3]),
    ([1, 2], [{"op": "add", "path": "/3", "value": 3}], None),
    ([1, 2], [{"op": "add", "path": "/01", "value": 3}], None),
    ([1, 2], [{"op": "remove", "path": "/2"}], None),
    ([1, 2], [{"op": "remove", "path": "/-"}], None),
    ([1, 2], [{"op": "replace", "path": "/-1", "value": 0}], None),
    # replace and remove need the target
    ({"a": 1}, [{"op": "replace", "path": "/b", "value": 2}], None),
    ({"a": 1}, [{"op": "remove", "path": "/b"}], None),
    # copy
    (
        {"a": [1, {"b": 2}]},
        [{"op": "copy", "from": "/a", "path": "/c"}],
        {"a": [1, {"b": 2}], "c": [1, {"b": 2}]},
    ),
    ({"a": 1}, [{"op": "copy", "from": "/x", "path": "/c"}], None),
    # move to itself changes nothing, into its own child fails
    ({"a": {"b": 1}}, [{"op": "move", "from": "/a", "path": "/a"}], {"a": {"b": 1}}),
    ({"a": {"b": 1}}, [{"op": "move", "from": "/a", "path": "/a/b/c"}], None),
    ({"a": {"b": 1}}, [{"op": "move", "from": "/a", "path": "/ab"}], {"ab": {"b": 1}}),
    # test compares as JSON does
    ({"n": 1}, [{"op": "test", "path": "/n", "value": 1.0}], {"n": 1}),
    ({"n": 1}, [{"op": "test", "path": "/n", "value": True}], None),
    ({"n": False}, [{"op": "test", "path": "/n", "value": 0}], None),
    (
        {"n": [1, {"a": None}]},
        [{"op": "test", "path": "/n", "value": [1, {"a": None}]}],
        {"n": [1, {"a": None}]},
    ),
    ({"n": {"a": 1}}, [{"op": "test", "path": "/n", "value": {"a": 1, "b": 2}}], None),
    # malformed operations
    ({}, [{"op": "jump", "path": "/a"}], None),
    ({}, [{"op": "add", "path": "a", "value": 1}], None),
    ({}, [{"op": "add", "path": "/a~2", "value": 1}], None),
    ({}, [{"op": "add", "path": "/a"}], None),
    ({}, [{"op": "copy", "path": "/a"}], None),
    ({}, [], None),
    ({}, {"op": "add"}, None),
]


class ApplyTest(SimpleTestCase):
    def test_vectors(self):
        for document, operations, expected in RFC_EXAMPLES + MORE:
            with self.subTest(patch=operations):
                if expected is None:
                    with self.assertRaises(patch.PatchError):
                        patch.apply(
                            document, operations, max_operations=MAX, max_bytes=BYTES
                        )
                else:
                    self.assertEqual(
                        patch.apply(
                            document, operations, max_operations=MAX, max_bytes=BYTES
                        ),
                        expected,
                    )

    def test_all_or_nothing(self):
        document = {"a": [1]}
        with self.assertRaises(patch.PatchError) as raised:
            patch.apply(
                document,
                [
                    {"op": "add", "path": "/a/-", "value": 2},
                    {"op": "test", "path": "/a/0", "value": 9},
                ],
                max_operations=MAX,
                max_bytes=BYTES,
            )
        self.assertEqual(raised.exception.index, 1)
        self.assertEqual(document, {"a": [1]})

    def test_values_are_copied(self):
        value = {"x": [1]}
        result = patch.apply(
            {},
            [{"op": "add", "path": "/v", "value": value}],
            max_operations=MAX,
            max_bytes=BYTES,
        )
        result["v"]["x"].append(2)
        self.assertEqual(value, {"x": [1]})

    def test_operation_cap(self):
        operations = [{"op": "test", "path": "", "value": {}}] * (MAX + 1)
        with self.assertRaises(patch.PatchError) as raised:
            patch.apply({}, operations, max_operations=MAX, max_bytes=BYTES)
        self.assertIsNone(raised.exception.index)
        patch.apply({}, operations[:MAX], max_operations=MAX, max_bytes=BYTES)

    def test_copies_are_bounded(self):
        # Each copy doubles the document: 30 operations would make a billion values.
        operations = [{"op": "add", "path": "/a", "value": [0] * 100}]
        operations += [{"op": "copy", "from": "/a", "path": "/a/-"}] * 30
        with self.assertRaises(patch.PatchError) as raised:
            patch.apply({}, operations, max_operations=MAX, max_bytes=BYTES)
        self.assertTrue(raised.exception.too_large)

    def test_copied_strings_count_by_their_length(self):
        # A string counts its length, not one: 1,000 copies of 250,000 characters are
        # refused at the second, before anything grows.
        document = {"s": "x" * 250_000}
        operations = [
            {"op": "copy", "from": "/s", "path": f"/c{i}"} for i in range(100)
        ]
        with self.assertRaises(patch.PatchError) as raised:
            patch.apply(document, operations, max_operations=MAX, max_bytes=BYTES)
        self.assertEqual(raised.exception.index, 1)
        self.assertTrue(raised.exception.too_large)

    def test_added_values_count_too(self):
        operations = [
            {"op": "add", "path": "/a", "value": "x" * 200_000},
            {"op": "replace", "path": "/a", "value": "y" * 200_000},
        ]
        with self.assertRaises(patch.PatchError) as raised:
            patch.apply({}, operations, max_operations=MAX, max_bytes=BYTES)
        self.assertEqual(raised.exception.index, 1)

    def test_deep_values_need_no_recursion(self):
        deep = []
        for _ in range(100_000):
            deep = [deep]
        self.assertTrue(patch.equal(deep, deep))

    def test_pointers(self):
        self.assertEqual(patch.parse_pointer(""), [])
        self.assertEqual(patch.parse_pointer("/a~1b/~0c/"), ["a/b", "~c", ""])
        self.assertEqual(patch.pointer_of(["a/b", "~c", 3]), "/a~1b/~0c/3")
        for bad in ("a", "/~", "/~2", None, 3):
            with self.subTest(pointer=bad), self.assertRaises(ValueError):
                patch.parse_pointer(bad)

    def test_deep_values_are_copied_without_recursion(self):
        deep = []
        for _ in range(100_000):
            deep = [deep]
        result = patch.apply(
            {},
            [{"op": "add", "path": "/d", "value": deep}],
            max_operations=MAX,
            max_bytes=BYTES,
        )
        self.assertIsNot(result["d"], deep)
