"""Tests of gamelab.learn.card with a made-up card: which cores are left out, and when there is no result. No torch needed."""
import contextlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.learn import card


class FakeCard:
    """16 pairs of cores; the pairs in `bad` make errors whenever they are tested, alone or with others."""
    uuid, pairs = "card-a", 16

    def __init__(self, *bad):
        self.bad, self.tested, self.working = set(bad), [], None
        self.holds, self.made = False, 0  # the test's data: are they on the card, and how often were they put there

    def wrong(self, pairs, seconds):
        self.tested.append((list(pairs), seconds))
        self.made += not self.holds
        self.holds = True
        return 7 * len(self.bad & set(pairs))

    def free(self):
        self.holds = False

    @contextlib.contextmanager
    def stream(self, pairs):
        self.working = list(pairs)
        try:
            yield
        finally:
            self.working = None


class Sound(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "learn" / "card.json"
        self.said = []
        card._left_out.clear()
        self.addCleanup(card._left_out.clear)

    def sound(self, fake):
        return card.sound(self.said.append, lambda: fake, self.file)

    def remember(self, **pairs):
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text(json.dumps({k.replace("_", "-"): v for k, v in pairs.items()}))

    def refused(self, fake, why):
        with self.assertRaisesRegex(RuntimeError, why), self.sound(fake):
            self.fail("the work started")

    def test_a_bad_pair_is_found_left_out_and_remembered(self):
        fake = FakeCard(5)
        rest = [p for p in range(16) if p != 5]
        with self.sound(fake) as dev:
            self.assertEqual((dev, fake.working), ("cuda", rest))
            self.assertEqual(fake.tested, [([p], card.PAIR_SECONDS) for p in range(16)] + [(rest, card.REST_SECONDS)])
        self.assertEqual(fake.tested[17:], [(rest, card.REST_SECONDS)])
        self.assertEqual(json.loads(self.file.read_text()), {"card-a": [5]})
        self.assertEqual([f.name for f in self.file.parent.iterdir()], ["card.json"])
        self.assertIn("30 of 32 cores", self.said[0])
        self.assertIn("5", self.said[0].split("left out")[1])

    def test_a_remembered_pair_is_left_out_although_this_search_is_clean(self):
        self.remember(card_a=[3], card_b=[9])
        fake = FakeCard(8)
        with self.sound(fake):
            self.assertEqual(fake.working, [p for p in range(16) if p not in (3, 8)])
        self.assertEqual(json.loads(self.file.read_text()), {"card-a": [3, 8], "card-b": [9]})

    def test_pairs_of_another_card_are_not_left_out(self):
        self.remember(card_b=[9])
        fake = FakeCard()
        with self.sound(fake):
            self.assertEqual(fake.working, list(range(16)))

    def test_a_second_fit_does_not_search_again_but_is_checked_after(self):
        fake = FakeCard(5)
        with self.sound(fake):
            pass
        fake.tested.clear()
        with self.sound(fake):
            self.assertEqual((fake.tested, 5 in fake.working), ([], False))
        self.assertEqual(len(fake.tested), 1)

    def test_errors_that_only_the_rest_together_shows_refuse_the_work(self):
        fake = FakeCard()
        fake.wrong = lambda pairs, seconds: int(len(pairs) > 1)
        self.refused(fake, "no result")
        self.refused(fake, "no result")  # and the refusal is not forgotten by the next fit

    def test_errors_after_the_work_give_no_result_and_the_next_fit_searches_again(self):
        fake = FakeCard()

        def fit():
            with self.sound(fake):
                fake.bad = {2}
                return "result"
        with self.assertRaisesRegex(RuntimeError, "no result"):
            fit()
        with self.sound(fake):
            self.assertNotIn(2, fake.working)

    def test_an_exception_of_the_work_passes_through(self):
        fake, error = FakeCard(), KeyError("mine")
        with self.assertRaises(KeyError) as got, self.sound(fake):
            fake.bad = {2}
            raise error
        self.assertIs(got.exception, error)
        self.assertIsNone(fake.working)

    def test_too_many_bad_pairs_refuse_the_card(self):
        with self.sound(FakeCard(1, 2, 3, 4)):
            pass
        card._left_out.clear()
        self.refused(FakeCard(5), "5 pairs.*card.json")
        self.assertEqual(json.loads(self.file.read_text()), {"card-a": [1, 2, 3, 4]})

    def test_a_search_that_finds_too_many_pairs_is_not_remembered(self):
        fake = FakeCard(*range(16))
        with self.assertRaisesRegex(RuntimeError, "16 pairs") as got, self.sound(fake):
            self.fail("the work started")
        self.assertNotIn("card.json", str(got.exception))
        self.assertEqual((self.file.exists(), fake.holds), (False, False))
        fake.bad = {5}
        with self.sound(fake):
            self.assertNotIn(5, fake.working)

    def test_a_test_of_the_rest_that_did_not_end_does_not_count_as_passed(self):
        for when in ("before", "after"):
            with self.subTest(when):
                card._left_out.clear()
                fake = FakeCard()

                def full(pairs, seconds, fake=fake):
                    n = FakeCard.wrong(fake, pairs, seconds)
                    if len(pairs) > 1:
                        raise MemoryError
                    return n
                if when == "before":
                    fake.wrong = full
                with self.assertRaises(MemoryError), self.sound(fake):
                    fake.wrong = full
                self.assertFalse(fake.holds)
                del fake.wrong
                fake.tested.clear()
                with self.sound(fake):
                    self.assertEqual(len(fake.tested), 17)

    def test_the_data_of_the_test_are_kept_in_the_search_and_freed_after_each_test(self):
        fake = FakeCard()
        with self.sound(fake):
            self.assertEqual((fake.made, fake.holds), (1, False))
        self.assertEqual((fake.made, fake.holds), (2, False))
        with self.assertRaisesRegex(RuntimeError, "no result"), self.sound(fake):
            fake.bad = {2}
        self.assertFalse(fake.holds)

    def test_no_card_is_the_processor_without_a_word(self):
        with self.sound(None) as dev:
            self.assertEqual(dev, "cpu")
        self.assertEqual((self.said, self.file.exists()), ([], False))

    def test_cores_that_cannot_be_chosen_are_the_processor_and_it_is_said(self):
        def closed():
            raise card.CannotChoose("no cuda.bindings")
        with card.sound(self.said.append, closed, self.file) as dev:
            self.assertEqual(dev, "cpu")
        self.assertEqual(len(self.said), 1)
        self.assertIn("no cuda.bindings", self.said[0])

    def test_other_bindings_that_raise_a_type_error_cannot_choose(self):
        torch = mock.MagicMock()
        torch.cuda.green_contexts._check_cuda_bindings.side_effect = TypeError("other bindings")
        with mock.patch.dict(sys.modules, {"torch": torch, "torch.cuda": torch.cuda}), \
                self.assertRaisesRegex(card.CannotChoose, "other bindings"):
            card._Card()

    def test_a_file_that_cannot_be_read_is_an_error_and_stays(self):
        self.file.parent.mkdir()
        for text in ('{"card-a": [3', "[]", '{"card-a": 3}', '{"card-a": ["3"]}'):
            self.file.write_text(text)
            fake = FakeCard()
            self.refused(fake, "card.json")
            self.assertEqual((self.file.read_text(), fake.tested), (text, []))


if __name__ == "__main__":
    unittest.main()
