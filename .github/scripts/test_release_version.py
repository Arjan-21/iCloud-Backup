import unittest
from release_version import next_tag


class ReleaseVersionTests(unittest.TestCase):
    def test_first_fork_release_continues_upstream_history(self):
        self.assertEqual(next_tag([], '## [0.15.16] - 2027-01-01'), 'v0.15.17')

    def test_numeric_order_and_ignore_dev_tags(self):
        self.assertEqual(next_tag(['v0.15.9', 'v0.15.17', 'v99.0.0-dev'], ''), 'v0.15.18')

    def test_tag_wins_over_stale_changelog(self):
        self.assertEqual(next_tag(['v1.0.0'], '## [0.15.16] - date'), 'v1.0.1')

    def test_empty_history(self):
        self.assertEqual(next_tag([], ''), 'v0.0.1')
