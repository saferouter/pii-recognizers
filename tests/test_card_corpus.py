"""Card-recognizer accuracy over the hand-labelled synthetic corpus.

evaluation/card_corpus.json labels the credit_card spans the recognizer is
expected to find (positives) and documents that carry none (negatives).
These tests pin the invariants the accuracy measurement reports: every
labelled span is found (recall 1.0) and no unlabelled document yields a
credit_card detection (false positives 0). The corpus is synthetic; the
rates it pins are synthetic-corpus rates, not real-world accuracy.
"""

import json
import os
import unittest

from saferouter_pii import detect

CLASS = "credit_card"
HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS_PATH = os.path.join(HERE, "..", "evaluation", "card_corpus.json")


def load_corpus():
    with open(CORPUS_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


def card_spans(text):
    return [(m["start"], m["end"]) for m in detect(text) if m["class"] == CLASS]


class CardCorpusAccuracy(unittest.TestCase):
    def setUp(self):
        self.corpus = load_corpus()

    def test_corpus_shape(self):
        self.assertEqual(self.corpus["measured_class"], CLASS)
        self.assertGreaterEqual(len(self.corpus["documents"]), 20)
        positives = [d for d in self.corpus["documents"] if d["labels"]]
        negatives = [d for d in self.corpus["documents"] if not d["labels"]]
        self.assertGreaterEqual(len(positives), 10)
        self.assertGreaterEqual(len(negatives), 10)

    def test_every_positive_label_is_found(self):
        missed = []
        for doc in self.corpus["documents"]:
            for label in doc["labels"]:
                if label["class"] != CLASS:
                    continue
                if (label["start"], label["end"]) not in card_spans(doc["text"]):
                    missed.append((doc["id"], label["surface"]))
        self.assertEqual(missed, [], "false negatives: %r" % (missed,))

    def test_no_negative_yields_a_card(self):
        false_positives = []
        for doc in self.corpus["documents"]:
            if doc["labels"]:
                continue
            spans = card_spans(doc["text"])
            if spans:
                false_positives.append((doc["id"], spans))
        self.assertEqual(false_positives, [], "false positives: %r" % (false_positives,))

    def test_category_coverage(self):
        categories = {doc["category"] for doc in self.corpus["documents"]}
        for required in (
            "expiry-context",
            "beside-numbers",
            "transaction-line",
            "formatting",
            "issuer-prefixes",
            "banking-tables",
            "expiry-lookalikes",
            "references",
        ):
            self.assertIn(required, categories)


if __name__ == "__main__":
    unittest.main()
