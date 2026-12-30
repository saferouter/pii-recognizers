import re

from ..core.context import CONTEXT_WINDOW, has_keyword_match
from ..core.digit_runs import digit_count, run_boundaries
from ..core.normalization import ascii_digits
from ..registry import RecognizerSpec, register_recognizer

# The regex consumes the whole digit run (13+ digits, separators allowed
# between digits, run-maximal, no upper length limit — the single greedy
# repetition scans linearly, like the bank pattern) instead of stopping
# before a following number: ``4111 1111 1111 1111 12/27`` used to either
# absorb the expiry into an 18-digit match (Luhn fails) or miss the card
# outright, and a finite bound would re-hide the card whenever a longer
# digit sequence follows. The ``narrow_fn`` hook re-finds the card inside
# the run. Candidate order:
#
#   1. the whole run, when it holds at most 19 digits — a grouped
#      4-4-4-4-3 card whose first 16 digits also pass Luhn must not be cut
#      short;
#   2. card-sized sub-spans between group boundaries, earliest start
#      first then shortest — a short preceding number
#      (``2 4111 1111 1111 1111``) used to hide the card because short
#      runs only considered prefixes from position 0. Candidates stay
#      group-aligned, card-sized (13–19 digits ending at a group
#      boundary) and Luhn-checked, and whole-run-first above keeps a
#      valid card from being cut short. Mid-run starts stay restricted
#      to runs that cannot themselves be one card: longer than 19
#      digits, or led by a single-digit group — no card grouping starts
#      with a lone digit, and the whole-run Luhn check above already
#      ruled position 0 out. Other short runs (the legacy 2-4-4-4-2
#      ABHA form, batch references) keep prefix-only candidates, so a
#      coincidental Luhn span cannot surface inside them.
#
# A long numeric table row is the other edge of the same coin: ten 4-digit
# cells separated by spaces are one 40-digit run, and every 4-cell window
# (4-4-4-4) passes Luhn about one time in ten — so ~50% of such rows used
# to report a payment card. Candidates must therefore also have a card
# layout (ungrouped, 4-4-4-4 with an optional short final group, or the
# 4-6-4 / 4-6-5 Amex/Diners shapes). A run of five or more equal-sized
# groups is treated as table-like, and a candidate that partially overlaps
# another card-layout candidate is ambiguous; either needs nearby card
# context (``card``, ``visa``, ...) to be accepted. Nested candidates (a
# card plus a short glued CVV/expiry) are not ambiguous, and the pinned
# cases with a distinct neighbouring number stay unambiguous.
_CARD_MIN_DIGITS = 13
_CARD_MAX_DIGITS = 19
_CARD_CONTEXT_KEYWORDS = (
    "card", "credit card", "debit card", "creditcard",
    "visa", "mastercard", "amex", "american express",
    "discover", "rupay", "diners", "jcb", "maestro", "unionpay",
)

_CREDIT_CARD = re.compile(
    r"(?<![A-Za-z0-9])(?<![0-9][ -])[0-9](?:[ -]?[0-9]){12,}"
    r"(?![ -]?[0-9])(?![A-Za-z0-9])"
)


def luhn_valid(value):
    digits = ascii_digits(value)
    if not digits:
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


# Whether a candidate span is formatted like a card number rather than a
# slice out of a generic digit run: ungrouped, grouped in fours with an
# optional final group of 1-4 digits, or the 4-6-4 / 4-6-5 card shapes.
def _has_card_layout(text):
    groups = re.split(r"[ -]", text)
    if len(groups) == 1:
        return True
    if (
        len(groups) == 3
        and len(groups[0]) == 4
        and len(groups[1]) == 6
        and len(groups[2]) in (4, 5)
    ):
        return True
    last = len(groups[-1])
    return 1 <= last <= 4 and all(len(group) == 4 for group in groups[:-1])


def _has_card_context(match, candidate):
    start = max(0, match["start"] + candidate["start"] - CONTEXT_WINDOW)
    end = min(
        len(match["text"]), match["start"] + candidate["end"] + CONTEXT_WINDOW
    )
    return has_keyword_match(_CARD_CONTEXT_KEYWORDS, match["text"][start:end])


def _narrow_card(raw, match, options=None):
    total_digits = digit_count(raw, 0, len(raw))
    # 1. The whole run, when it is card-sized and Luhn-valid.
    if (
        _CARD_MIN_DIGITS <= total_digits <= _CARD_MAX_DIGITS
        and luhn_valid(raw)
    ):
        return {"start": match["start"], "end": match["end"]}
    # 2. Every card-sized sub-span between group boundaries, earliest
    #    start first then shortest. Starts sit at 0 or after a separator,
    #    ends immediately before one (or at the run end) — mid-run starts
    #    only where the run cannot itself be a single card (see above).
    boundaries = run_boundaries(raw)
    starts = [0]
    ends = []
    mid_run = total_digits > _CARD_MAX_DIGITS or boundaries[1] == 1
    for boundary in boundaries:
        if boundary in (0, len(raw)):
            continue
        if mid_run:
            starts.append(boundary + 1)
        ends.append(boundary)
    ends.append(len(raw))
    ends.sort()
    groups = re.split(r"[ -]", raw)
    uniform_run = len(groups) >= 5 and all(
        len(group) == len(groups[0]) for group in groups
    )
    candidates = []
    # Both sequences ascend: one forward pointer per outer step keeps
    # the scan linear in the run length.
    first_end = 0
    for start in starts:
        while first_end < len(ends) and ends[first_end] <= start:
            first_end += 1
        for end_index in range(first_end, len(ends)):
            end = ends[end_index]
            count = digit_count(raw, start, end)
            if count > _CARD_MAX_DIGITS:
                break
            if count < _CARD_MIN_DIGITS:
                continue
            text = raw[start:end]
            if not _has_card_layout(text):
                continue
            candidates.append(
                {
                    "start": start,
                    "end": end,
                    "text": text,
                    "ambiguous": uniform_run,
                }
            )
    # Partial overlaps are sliding windows through the same table-like
    # run; containment (a card plus a glued CVV/expiry) is not ambiguous.
    for i, candidate in enumerate(candidates):
        for other in candidates[i + 1 :]:
            if other["start"] >= candidate["end"]:
                break
            if (
                other["start"] > candidate["start"]
                and other["end"] > candidate["end"]
            ):
                candidate["ambiguous"] = True
                other["ambiguous"] = True
    for candidate in candidates:
        if candidate["ambiguous"] and not _has_card_context(match, candidate):
            continue
        if luhn_valid(candidate["text"]):
            return {
                "start": match["start"] + candidate["start"],
                "end": match["start"] + candidate["end"],
            }
    return None


register_recognizer(
    RecognizerSpec(
        id="credit_card",
        entity_type="CREDIT_CARD",
        category="financial",
        region="GLOBAL",
        countries=(),
        sensitivity="high",
        description="Payment card number (Luhn checked)",
        regex=_CREDIT_CARD,
        placeholder="<CREDIT_CARD>",
        priority=20,
        checksum_validated=True,
        aliases=("creditcard",),
        validator=luhn_valid,
        canonicalizer=ascii_digits,
        narrow_fn=_narrow_card,
    )
)
