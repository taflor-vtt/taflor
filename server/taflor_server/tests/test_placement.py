"""Free placement of new objects (``placement``): the pruned search against a brute force,
``free_positions`` and the speed on a crowded table."""

import math
import random
from unittest import mock

from django.test import SimpleTestCase

from taflor_server import placement


def brute_force_position(boxes, x, y, width, height, margin):
    """The nearest free candidate, tested against every box: the reference."""
    grown = [(a - margin, b - margin, c + margin, d + margin) for a, b, c, d in boxes]

    def free(cx, cy):
        rect = (cx, cy, cx + width, cy + height)
        return not any(placement._overlaps(rect, box) for box in grown)

    if free(x, y):
        return x, y
    candidates = [
        (max(b[2] for b in grown), y),
        (min(b[0] for b in grown) - width, y),
        (x, max(b[3] for b in grown)),
        (x, min(b[1] for b in grown) - height),
    ]
    for left, top, right, bottom in grown:
        for cy in (y, top, bottom - height):
            candidates += [(right, cy), (left - width, cy)]
        for cx in (x, left, right - width):
            candidates += [(cx, bottom), (cx, top - height)]
    return min(
        (c for c in candidates if free(*c)),
        key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2,
    )


class FreePositionTests(SimpleTestCase):
    def test_pruned_search_finds_the_nearest_free_spot(self):
        self.assertEqual(
            placement.free_position([(0, 0, 100, 100)], 500, 0, 200, 100), (500, 0)
        )
        self.assertEqual(
            placement.free_position([(0, 0, 100, 100)], 0, 0, 200, 100, margin=10),
            (110, 0),
        )
        rng = random.Random(7)
        for case in range(60):
            boxes = []
            for _ in range(rng.randrange(1, 40)):
                x, y = rng.uniform(-3000, 3000), rng.uniform(-3000, 3000)
                boxes.append((x, y, x + rng.uniform(50, 900), y + rng.uniform(50, 900)))
            request = (rng.uniform(-2000, 2000), rng.uniform(-2000, 2000))
            size = (rng.uniform(200, 1600), rng.uniform(200, 1000))
            with self.subTest(case=case):
                got = placement.free_position(boxes, *request, *size, margin=40)
                expected = brute_force_position(boxes, *request, *size, margin=40)
                self.assertAlmostEqual(
                    math.dist(got, request), math.dist(expected, request)
                )

        # The result stays inside the coordinate range.
        edge = placement.MAX_COORDINATE
        x, y = placement.free_position(
            [(edge - 500, 0, edge, 500)], edge - 400, 0, 1600, 1000
        )
        self.assertLessEqual(x + 1600, edge)
        self.assertGreaterEqual(x, -edge)

        # Rotated objects count with their turned bounds.
        for got, expected in zip(
            placement.bounds(0, 0, 200, 100, 90), (50, -50, 150, 150), strict=True
        ):
            self.assertAlmostEqual(got, expected)

    def test_many_positions_tile_next_to_each_other_and_cover_nothing(self):
        # A wall right of the request and a block on it.
        boxes = [(30, -500, 60, 500), (-40, -40, 0, 0)]
        positions = placement.free_positions(boxes, 30, 0, 0, 10, 10, margin=0)
        self.assertEqual(len(positions), 30)
        self.assertEqual(positions[0], (0, 0))
        rects = [(x, y, x + 10, y + 10) for x, y in positions]
        for index, rect in enumerate(rects):
            others = [*boxes, *rects[:index], *rects[index + 1 :]]
            self.assertFalse(any(placement._overlaps(rect, box) for box in others))
            # On the lattice through the first.
            self.assertEqual((rect[0] % 10, rect[1] % 10), (0, 0))
        self.assertEqual(placement.free_positions(boxes, 0, 0, 0, 10, 10), [])

    def test_dense_table_is_placed_quickly(self):
        # 2025 tokens, 50 px apart: the request in the middle must leave the
        # whole crowd behind.
        boxes = [
            (col * 150, row * 150, col * 150 + 100, row * 150 + 100)
            for row in range(45)
            for col in range(45)
        ]
        # The work is counted, not timed: under a loaded parallel run even
        # this thread's CPU time grows. The grid index needs about 115,000
        # overlap tests here; checking every candidate against every box
        # would need about 40 million.
        overlaps = placement._overlaps
        tests = 0

        def counting(a, b):
            nonlocal tests
            tests += 1
            return overlaps(a, b)

        with mock.patch.object(placement, "_overlaps", counting):
            x, y = placement.free_position(boxes, 3000, 3000, 1600, 1000)
        rect = (x, y, x + 1600, y + 1000)
        grown = [(a - 80, b - 80, c + 80, d + 80) for a, b, c, d in boxes]
        self.assertFalse(any(overlaps(rect, b) for b in grown))
        self.assertLess(tests, 250_000)
