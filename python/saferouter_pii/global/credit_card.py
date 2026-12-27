import re

from ..core.digit_runs import candidate_spans, digit_count, run_boundaries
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
#   2. short runs keep prefix candidates, shortest first (a trailing glued
#      number must not extend the card);
#   3. only runs longer than 19 digits consider mid-run starts (earliest
#      start first, then shortest) so a preceding number cannot hide the
#      card — restricting mid-run starts to long runs keeps coincidental
#      Luhn spans from surfacing inside other identifiers.
_CARD_MIN_DIGITS = 13
_CARD_MAX_DIGITS = 19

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


def _narrow_card(raw, match, options=None):
    total_digits = digit_count(raw, 0, len(raw))
    # 1. The whole run, when it is card-sized and Luhn-valid.
    if (
        _CARD_MIN_DIGITS <= total_digits <= _CARD_MAX_DIGITS
        and luhn_valid(raw)
    ):
        return {"start": match["start"], "end": match["end"]}
    if total_digits > _CARD_MAX_DIGITS:
        # 3. Long run: every card-sized sub-span between group boundaries,
        #    earliest start first then shortest. Starts sit after a
        #    separator, ends immediately before one (or at the run end).
        starts = [0]
        ends = []
        for boundary in run_boundaries(raw):
            if boundary not in (0, len(raw)):
                starts.append(boundary + 1)
                ends.append(boundary)
        ends.append(len(raw))
        ends.sort()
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
                text = match["text"][match["start"] + start : match["start"] + end]
                if luhn_valid(text):
                    return {
                        "start": match["start"] + start,
                        "end": match["start"] + end,
                    }
        return None
    # 2. Short run: card-length prefixes ending at a group boundary,
    #    shortest first.
    for start, end, _count in candidate_spans(
        raw, 0, _CARD_MIN_DIGITS, _CARD_MAX_DIGITS
    ):
        text = match["text"][match["start"] + start : match["start"] + end]
        if luhn_valid(text):
            return {"start": match["start"] + start, "end": match["start"] + end}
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
