import re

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
