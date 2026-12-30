"""Trailing glued numbers (expiry dates, CVVs, issue years, references) used
to be absorbed by greedy digit-run matches and fail validation with no
retry, hiding the identifier — or (for UPI/ABHA addresses) matched the front
of an email hostname. Mirrors js/glue.test.mjs."""

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

import saferouter_pii as sp  # noqa: E402


class GluedNumberTest(unittest.TestCase):
    def test_trailing_glued_number_does_not_hide_a_payment_card(self):
        for text, match, redacted in (
            ("card 4111 1111 1111 1111 12/27", "4111 1111 1111 1111", "card <CREDIT_CARD> 12/27"),
            ("card 4111111111111111 123", "4111111111111111", "card <CREDIT_CARD> 123"),
            ("card 4111 1111 1111 1111 2027", "4111 1111 1111 1111", "card <CREDIT_CARD> 2027"),
            ("card 4111 1111 1111 1111 123", "4111 1111 1111 1111", "card <CREDIT_CARD> 123"),
        ):
            with self.subTest(text=text):
                found = sp.detect(text)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["class"], "credit_card")
                self.assertEqual(found[0]["text"], match)
                self.assertEqual(found[0]["canonical"], "4111111111111111")
                self.assertEqual(sp.redact(text), redacted)

    def test_ungrouped_glued_run_is_not_a_card(self):
        # Without separator boundaries the card prefix cannot be
        # distinguished from the glued digits; no card is reported (a weak
        # bank candidate may claim the run, as before the fix).
        found = sp.detect("card 41111111111111112027")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["class"], "bank")
        self.assertEqual(found[0]["strength"], "weak")

    def test_trailing_glued_number_does_not_hide_an_aadhaar_number(self):
        for text, match, redacted in (
            ("Aadhaar 2345 6789 0124 2026", "2345 6789 0124", "Aadhaar <AADHAAR> 2026"),
            ("Aadhaar 2345-6789-0124 2026", "2345-6789-0124", "Aadhaar <AADHAAR> 2026"),
        ):
            with self.subTest(text=text):
                found = sp.detect(text)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["class"], "aadhaar")
                self.assertEqual(found[0]["text"], match)
                self.assertEqual(sp.redact(text), redacted)
        # An invalid Aadhaar stays rejected even with glue around it (the
        # coincidental Luhn-valid card claim over the whole run predates
        # this fix and is unchanged).
        self.assertFalse(
            any(m["class"] == "aadhaar" for m in sp.detect("Aadhaar 2345 6789 0125 2026"))
        )

    def test_trailing_glued_numbers_do_not_hide_mobile_numbers(self):
        for text, expected in (
            ("call 9876543210 123", ("mobile", "9876543210")),
            ("call 98765 43210 123", ("mobile", "98765 43210")),
            ("call +91 98765 43210 123", ("mobile91", "+91 98765 43210")),
        ):
            with self.subTest(text=text):
                found = sp.detect(text)
                self.assertEqual(len(found), 1)
                self.assertEqual((found[0]["class"], found[0]["text"]), expected)

    def test_trailing_glued_numbers_do_not_hide_an_abha_number(self):
        glued = sp.detect("ABHA 12-3456-7890-1234 5678")
        self.assertEqual(len(glued), 1)
        self.assertEqual(glued[0]["class"], "abha")
        self.assertEqual(glued[0]["text"], "12-3456-7890-1234")
        # The legacy 16-digit form wins over its valid 14-digit prefix.
        legacy = sp.detect("ABHA 12-3456-7890-1234-56 78")
        self.assertEqual(len(legacy), 1)
        self.assertEqual(legacy[0]["text"], "12-3456-7890-1234-56")

    def test_trailing_glued_numbers_do_not_hide_a_singapore_phone(self):
        found = sp.detect("call 8123 4567 1234")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["class"], "sg_phone")
        self.assertEqual(found[0]["text"], "8123 4567")

    def test_a_following_word_does_not_hide_an_iban(self):
        for text, match in (
            ("BE68539007547034 from John", "BE68539007547034"),
            ("BE68 5390 0754 7034 then pay", "BE68 5390 0754 7034"),
            ("IBAN DE89 3704 0044 0532 0130 00 paid", "DE89 3704 0044 0532 0130 00"),
            ("GB82 WEST 1234 5698 7654 32 paid", "GB82 WEST 1234 5698 7654 32"),
        ):
            with self.subTest(text=text):
                found = sp.detect(text)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["class"], "iban")
                self.assertEqual(found[0]["text"], match)
        # Lowercase input keeps matching, and a wrong country length is not
        # reported even when a longer shape would fit.
        self.assertEqual(sp.detect("be68539007547034")[0]["canonical"], "BE68539007547034")
        self.assertEqual(sp.detect("DE68539007547034 from John"), [])

    def test_upi_handle_is_not_reported_for_an_email_hostname(self):
        self.assertEqual(sp.detect("pay john@gmail.com", classes=["upi"]), [])
        self.assertEqual(
            sp.redact("pay john@gmail.com", classes=["upi"]),
            "pay john@gmail.com",
        )
        self.assertEqual(sp.detect("pay john@gmail.com")[0]["class"], "email")
        # A real UPI handle without a hostname suffix still matches.
        found = sp.detect("pay priya@okhdfcbank", classes=["upi"])
        self.assertEqual([m["text"] for m in found], ["priya@okhdfcbank"])
        # An ABHA address is not reported inside a dotted hostname either.
        self.assertEqual(sp.detect("mail x@abdm.com", classes=["abha_address"]), [])

    def test_card_followed_by_a_long_glued_digit_sequence_is_still_detected(self):
        # The run pattern has no upper length limit: a finite bound would
        # re-hide the card whenever a longer digit sequence follows.
        for tail in (
            "12345678901234567890",
            "1234567890123456789012345678901234567890",
        ):
            with self.subTest(tail=tail):
                text = f"card 4111 1111 1111 1111 {tail}"
                found = sp.detect(text)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["class"], "credit_card")
                self.assertEqual(found[0]["text"], "4111 1111 1111 1111")
                self.assertEqual(found[0]["canonical"], "4111111111111111")
                self.assertEqual(sp.redact(text), f"card <CREDIT_CARD> {tail}")
        # Ungrouped card prefix with a long glued run: the separator
        # boundary after the card disambiguates the split.
        ungrouped = sp.detect("card 4111111111111111 12345678901234567890")
        self.assertEqual(len(ungrouped), 1)
        self.assertEqual(ungrouped[0]["class"], "credit_card")
        self.assertEqual(ungrouped[0]["text"], "4111111111111111")

    def test_narrow_fn_must_return_offsets_inside_the_matched_span(self):
        import re

        from saferouter_pii.registry import RecognizerSpec, register_recognizer
        from saferouter_pii.registry.registry import (
            _REGISTRATION_ORDER,
            _REGISTRY,
        )

        state = {"narrow": None}

        def narrow(raw, match, options=None):
            value = state["narrow"]
            if value is None or isinstance(value, str):
                return value
            return {
                "start": match["start"] + value["start"],
                "end": match["start"] + value["end"],
            }

        register_recognizer(
            RecognizerSpec(
                id="narrow_test",
                entity_type="NARROW_TEST",
                category="personal",
                region="GLOBAL",
                countries=(),
                sensitivity="low",
                description="narrow contract probe",
                regex=re.compile(r"NARROWBOOM[0-9]{4}"),
                placeholder="<NARROW_TEST>",
                priority=9999,
                narrow_fn=narrow,
            )
        )
        try:
            # Valid narrowing keeps the span inside the match.
            state["narrow"] = {"start": 0, "end": 10}
            found = sp.detect("x NARROWBOOM1234 y")
            self.assertEqual(
                [(m["class"], m["text"]) for m in found],
                [("narrow_test", "NARROWBOOM")],
            )

            text = "x NARROWBOOM1234 y"
            for bad in (
                {"start": 0, "end": 999},
                {"start": -3, "end": 10},
                {"start": 2, "end": 2},
                {"start": "0", "end": 10},
                "NARROWBOOM1234",
                None,
            ):
                with self.subTest(bad=bad):
                    state["narrow"] = bad
                    if bad is None:
                        # A falsy return is the documented rejection path,
                        # not an error.
                        self.assertEqual(sp.detect(text), [])
                    else:
                        with self.assertRaises(TypeError):
                            sp.detect(text)
        finally:
            state["narrow"] = None
            _REGISTRY.pop("narrow_test", None)
            if "narrow_test" in _REGISTRATION_ORDER:
                _REGISTRATION_ORDER.remove("narrow_test")

    def test_an_aadhaar_number_wins_over_the_singapore_phone_shape(self):
        # `834567890123` is Verhoeff-valid and starts with 8, so the SG
        # phone shape (6/8/9 + 7 digits) also fits its first 8 digits. The
        # checksum wins: the whole Aadhaar is reported and redacted, not a
        # cut phone.
        text = "call 8345 6789 0123"
        found = sp.detect(text)
        self.assertEqual(
            [(m["class"], m["text"]) for m in found],
            [("aadhaar", "8345 6789 0123")],
        )
        self.assertEqual(sp.redact(text), "call <AADHAAR>")
        # Without a valid checksum the phone shape still claims the run.
        phone = sp.detect("call 8123 4567 2026")
        self.assertEqual(
            [(m["class"], m["text"]) for m in phone],
            [("sg_phone", "8123 4567")],
        )

    def test_an_aadhaar_number_starting_mid_run_is_not_cut_into_a_phone(self):
        # The run starts with a non-phone digit, so the SG phone regex
        # matches only `6789 0124` and its checksum test used to see just
        # those 8 digits — the Aadhaar was cut mid-run. The enclosing run
        # is 12 digits and Verhoeff-valid, so the whole number is reported.
        for text, match, redacted in (
            ("Aadhaar 2345 6789 0124 phone", "2345 6789 0124", "Aadhaar <AADHAAR> phone"),
            ("Aadhaar 2345-6789-0124 phone", "2345-6789-0124", "Aadhaar <AADHAAR> phone"),
        ):
            found = sp.detect(text)
            self.assertEqual(
                [(m["class"], m["text"]) for m in found],
                [("aadhaar", match)],
            )
            self.assertEqual(found[0]["canonical"], "234567890124")
            self.assertEqual(sp.redact(text), redacted)
        # Without a valid checksum the mid-run phone candidate stays.
        phone = sp.detect("call 2345 6789 2026")
        self.assertEqual(
            [(m["class"], m["text"]) for m in phone],
            [("sg_phone", "6789 2026")],
        )

    def test_a_19_digit_card_is_not_cut_short_by_its_valid_prefix(self):
        # `4111111111111111003` passes Luhn as a whole AND its first 16
        # digits pass Luhn; the whole run must be reported.
        text = "card 4111 1111 1111 1111 003"
        found = sp.detect(text)
        self.assertEqual(
            [(m["class"], m["text"]) for m in found],
            [("credit_card", "4111 1111 1111 1111 003")],
        )
        self.assertEqual(found[0]["canonical"], "4111111111111111003")
        self.assertEqual(sp.redact(text), "card <CREDIT_CARD>")
        # A shorter glued number that does not extend the Luhn-valid run is
        # still left in place (shortest-first on the full-run reject).
        cvv = sp.detect("card 4111 1111 1111 1111 123")
        self.assertEqual([m["text"] for m in cvv], ["4111 1111 1111 1111"])

    def test_a_card_is_detected_after_a_preceding_number(self):
        text = "ref 9876543210123456 4111 1111 1111 1111"
        found = sp.detect(text)
        cards = [m for m in found if m["class"] == "credit_card"]
        self.assertTrue(cards, str(found))
        self.assertEqual(cards[0]["text"], "4111 1111 1111 1111")
        self.assertEqual(
            text[cards[0]["start"]:cards[0]["end"]], "4111 1111 1111 1111"
        )
        self.assertIn("<CREDIT_CARD>", sp.redact(text))

    def test_a_card_behind_a_short_preceding_number_is_not_missed(self):
        # The run holds 17 digits: the whole run fails Luhn, and short runs
        # used to consider only prefixes from position 0 — the card starts
        # at a group boundary, so it was missed (or the run went to a weak
        # bank claim). A lone-digit leading group cannot begin a card, so
        # card-sized group-aligned spans may now start after it, earliest
        # start then shortest.
        for text, match, redacted in (
            ("2 4111 1111 1111 1111", "4111 1111 1111 1111", "2 <CREDIT_CARD>"),
            ("card 2 4111 1111 1111 1111", "4111 1111 1111 1111", "card 2 <CREDIT_CARD>"),
        ):
            found = sp.detect(text)
            self.assertEqual(
                [(m["class"], m["text"]) for m in found],
                [("credit_card", match)],
                text,
            )
            self.assertEqual(found[0]["canonical"], "4111111111111111", text)
            self.assertEqual(sp.redact(text), redacted, text)
        # Checksum beats shape: the Luhn-valid group-aligned span wins over
        # the bank-context run (same precedent as Aadhaar over sg_phone).
        # The long-run control `ref 9876543210123456 4111 1111 1111 1111`
        # and the whole-19-digit-run control `card 4111 1111 1111 1111 003`
        # are pinned above and unchanged.
        self.assertEqual(
            [
                (m["class"], m["text"])
                for m in sp.detect("bank account 2 4111 1111 1111 1111")
            ],
            [("credit_card", "4111 1111 1111 1111")],
        )

    def test_rows_of_four_digit_table_cells_are_not_payment_cards(self):
        # Ten 4-digit cells are a 40-digit run, and every card-sized
        # 4-4-4-4 window passes Luhn about one time in ten: before the table
        # guard, ~50% of such rows reported a card.
        for text in (
            "0204 0165 5431 6349 9100 1124 4958 5483 5961 7834",
            "9549 5468 6672 6569 6234 1612 9290 7674 4570 7256",
            "9999 1234 4111 1111 1111 1111 2027 5678",
            "0204-0165-5431-6349-9100-1124-4958-5483-5961-7834",
        ):
            with self.subTest(text=text):
                self.assertFalse(
                    any(m["class"] == "credit_card" for m in sp.detect(text))
                )
        # Card context still resolves an ambiguous uniform row.
        labelled = sp.detect("card 4111 1111 1111 1111 2027")
        self.assertEqual(
            [(m["class"], m["text"]) for m in labelled],
            [("credit_card", "4111 1111 1111 1111")],
        )
        # A short glued CVV is a nested span, not a sliding table window: no
        # label is needed to disambiguate it.
        cvv = sp.detect("4111 1111 1111 1111 123")
        self.assertEqual(
            [(m["class"], m["text"]) for m in cvv],
            [("credit_card", "4111 1111 1111 1111")],
        )

    def test_a_real_card_beside_other_numbers_is_found_without_the_word_card(self):
        # The table guard made every window of a uniform run ambiguous, which
        # also hid real cards sitting next to other numbers. The run's own
        # structure carries the card's identity in three shapes.
        for text, match in (
            # a year glued in front — the card is anchored at the run's end
            # and only the year group is left over;
            ("2026 4111 1111 1111 1111", "4111 1111 1111 1111"),
            # the same with the year trailing — the card is anchored at
            # the run's start;
            ("4111 1111 1111 1111 2027", "4111 1111 1111 1111"),
            # cards written back to back — the run tiles completely into
            # issuer-prefixed Luhn cards, which no sliding table window
            # does; one span per run, so the first card is the one
            # reported;
            ("4111 1111 1111 1111 5500 0000 0000 0004", "4111 1111 1111 1111"),
            # the year may sit at the far edge of a tiled run, in either
            # position: two cards plus a date.
            ("4111 1111 1111 1111 5500 0000 0000 0004 2027", "4111 1111 1111 1111"),
            ("2027 4111 1111 1111 1111 5500 0000 0000 0004", "4111 1111 1111 1111"),
            # an expiry glued to the card reads as a date too — month-first
            # MMYY, alone or at a tiled run's edge.
            ("4111 1111 1111 1111 1228", "4111 1111 1111 1111"),
            ("4111 1111 1111 1111 5500 0000 0000 0004 1228", "4111 1111 1111 1111"),
            # a short reference chip in front — chip-created starts are
            # held to a full 16-digit 4-4-4-4 card so the ABHA family
            # keeps its spans.
            ("12 4111 1111 1111 1111", "4111 1111 1111 1111"),
        ):
            with self.subTest(text=text):
                found = sp.detect(text)
                self.assertEqual(
                    [(m["class"], m["text"]) for m in found],
                    [("credit_card", match)],
                )
                self.assertEqual(found[0]["canonical"], "4111111111111111")
        # The issuer prefix is part of the evidence: an anchored window
        # whose leading digits name no issuer stays suppressed, and so does
        # a card with more than one group left over on its side of the run
        # — two junk cells read as a table row, one glued year does not.
        self.assertFalse(
            any(
                m["class"] == "credit_card"
                for m in sp.detect("9999 1234 4111 1111 1111 1111")
            )
        )
        # The leftover group must read like a date: that is the evidence
        # it is a card's year or month-first expiry, not another cell of
        # the row. A random 4-digit leftover would otherwise make five
        # uniform cells read as a card whenever one window passes Luhn
        # (measured ~5% of such runs before the date shape, ~0.5% after —
        # an expiry's month range is the wider of the two shapes).
        for text in ("4111 1111 1111 1111 5678", "6011 1111 1111 1111 8888"):
            self.assertFalse(
                any(
                    m["class"] == "credit_card"
                    for m in sp.detect(text)
                ),
                text,
            )
        # And the two-card tiling never rescues a table row: a partial
        # tiling (one Luhn-valid tile, one not) is exactly the
        # sliding-window shape.
        self.assertFalse(
            any(
                m["class"] == "credit_card"
                for m in sp.detect("4111 1111 1111 1111 1111 1111 1111 1111")
            )
        )

    def test_bank_context_keeps_phone_narrows_from_splitting_an_account_run(self):
        # `9876543210 1234` is one bank-shaped run: mobile, mobile91 and
        # the NANP phone shape decline it when bank context names it AND
        # the run holds more digits than the phone, so the bank
        # recognizer claims the run whole under the default scope and the
        # India scope alike (the NANP claim over the first 10 digits used
        # to pre-empt it under the default scope). Under the US scope no
        # bank recognizer can match the spaced run, so nothing claims —
        # the context still rules out a phone.
        found = sp.detect("bank account 9876543210 1234")
        self.assertEqual(
            [(m["class"], m["text"]) for m in found],
            [("bank", "9876543210 1234")],
        )
        self.assertEqual(
            [
                (m["class"], m["text"])
                for m in sp.detect(
                    "bank account 9876543210 1234", countries=["IN"]
                )
            ],
            [("bank", "9876543210 1234")],
        )
        self.assertEqual(
            sp.detect("bank account 9876543210 1234", countries=["US"]),
            [],
        )
        # A run that is exactly the phone's length cannot be split: mobile
        # keeps it, as pinned by the cross-class claiming tests.
        self.assertEqual(
            [(m["class"], m["text"]) for m in sp.detect("bank account 9876543210")],
            [("mobile", "9876543210")],
        )
        # Phone detection away from bank context is unchanged.
        self.assertEqual(
            [(m["class"], m["text"]) for m in sp.detect("call 9876543210 123")],
            [("mobile", "9876543210")],
        )
        # The NANP recognizer keeps the pinned glued-pair behaviour: both
        # numbers of `call 9876543210 9876543210` stay detected.
        self.assertEqual(
            [m["text"] for m in sp.detect("call 9876543210 9876543210")],
            ["9876543210", "9876543210"],
        )

    def test_first_number_of_a_glued_run_wins_and_the_rest_stays_detected(self):
        # A separator-glued pair of phones: the old guard missed the first
        # one entirely. Both numbers are still detected; the second was and
        # remains a US-phone-shape claim under the global scope.
        found = sp.detect("call 9876543210 9876543210")
        self.assertEqual([m["text"] for m in found], ["9876543210", "9876543210"])


if __name__ == "__main__":
    unittest.main()
