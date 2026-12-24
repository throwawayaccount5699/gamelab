"""Part 2 of the comparison in tests/clean_streams_readers.py, which says why it is cut (ENV-9)."""
import unittest

from tests import clean_streams_readers


class ReadersTest(clean_streams_readers.Readers, unittest.TestCase):
    part = 1
