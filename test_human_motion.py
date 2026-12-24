import math
import random
import unittest

from human_motion import human_path


class HumanMotionTest(unittest.TestCase):
    def paths(self, end, n=300):
        return [human_path((0, 0), end, random.Random(seed)) for seed in range(n)]

    def test_always_ends_exactly_on_target(self):
        for end in ((5, 0), (-40, 30), (900, -500), (0, 1400)):
            for points, _ in self.paths(end):
                self.assertEqual(points[-1], end)

    def test_tiny_moves_skip(self):
        self.assertEqual(human_path((10, 10), (12, 11)), ([], 0.0))

    def test_repeats_differ(self):
        self.assertGreater(len({tuple(p) for p, _ in self.paths((800, 400), 20)}), 18)

    def test_stays_quick_and_near_the_line(self):
        for points, delay in self.paths((1500, 0)):
            self.assertLess(len(points) * delay, 0.8)
            self.assertLess(max(abs(y) for _, y in points), 100)
            self.assertLess(max(x for x, _ in points), 1550)

    def test_no_jumps_and_top_speed_comes_early(self):
        peaks = []
        for points, _ in self.paths((1000, 0)):
            steps = [math.dist(a, b) for a, b in zip([(0, 0), *points], points)]
            self.assertLess(steps[-1], 12)
            self.assertLess(max(steps), 110)
            peaks.append(steps.index(max(steps)) / len(steps))
        self.assertLess(sum(peaks) / len(peaks), 0.5)


if __name__ == '__main__':
    unittest.main()
