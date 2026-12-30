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
# context (``card``, ``visa``, ...) to be accepted — except where the
# run's own structure carries the card's identity: a candidate whose
# leading digits are a known issuer number (IIN) is accepted without
# context when it is anchored at the run's edge with at most two groups
# left over (a year or a short reference glued to a real card), or when
# the whole run tiles into such candidates (cards written back to back).
# Nested candidates (a card plus a short glued CVV/expiry) are not
# ambiguous, and the pinned cases with a distinct neighbouring number stay
# unambiguous.
_CARD_MIN_DIGITS = 13
_CARD_MAX_DIGITS = 19
_CARD_CONTEXT_KEYWORDS = (
    "card", "credit card", "debit card", "creditcard",
    "visa", "mastercard", "amex", "american express",
    "discover", "rupay", "diners", "jcb", "maestro", "unionpay",
)


def _has_issuer_prefix(text):
    """Whether the candidate's leading digits name a card issuer (IIN/BIN).

    Visa, Mastercard, Amex, Diners, Discover, JCB or UnionPay. Maestro and
    the other regional ranges are deliberately absent — they would sweep
    most random leading digits back in and reopen the numeric-table noise.
    """
    digits = []
    for ch in text:
        if len(digits) >= 4:
            break
        if ch.isdigit() and ch.isascii():
            digits.append(ch)
        else:
            break  # the leading group ends at the first separator
    if not digits:
        return False
    if digits[0] == "4":
        return True  # Visa
    two = int("".join(digits[:2])) if len(digits) >= 2 else int(digits[0])
    if two in (34, 37):  # Amex
        return True
    if two in (36, 38):  # Diners Club
        return True
    if two == 62:  # UnionPay
        return True
    if two == 65:  # Discover
        return True
    if 51 <= two <= 55:  # Mastercard
        return True
    three = int("".join(digits[:3])) if len(digits) >= 3 else two
    if 644 <= three <= 649:  # Discover
        return True
    if 300 <= three <= 305:  # Diners Club
        return True
    four = int("".join(digits[:4])) if len(digits) >= 4 else three
    if 2221 <= four <= 2720:  # Mastercard
        return True
    if 3528 <= four <= 3589:  # JCB
        return True
    return False


# A lone group left over at a run's edge counts as a card's date context
# only when it reads like a date: a year (19xx/20xx) or a month-first
# expiry (MMYY, month 01-12 — ``1228`` is a card's 12/28). Any other
# 4-digit shape is indistinguishable from another cell of a table row.
_YEAR_GROUP = re.compile(r"(?:19|20)\d{2}")
_EXPIRY_GROUP = re.compile(r"(?:0[1-9]|1[0-2])\d{2}")


def _is_date_group(group):
    return (
        _YEAR_GROUP.fullmatch(group) is not None
        or _EXPIRY_GROUP.fullmatch(group) is not None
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
    #    only where the run cannot itself be a single card: longer than 19
    #    digits, or led by a short group no card grouping begins with (a
    #    lone digit, or the 2-3 digit reference chip ``12 4111 1111 1111
    #    1111``). A chip-created start is held to a full 16-digit 4-4-4-4
    #    card — the legacy ABHA family (2-4-4-4-2/2-4-4-4) shares that
    #    leading shape, and its trailing groups belong to the ABHA number,
    #    not to a 14-digit card slice.
    boundaries = run_boundaries(raw)
    starts = [0]
    ends = []
    lead_group = boundaries[1] if len(boundaries) > 1 else 0
    chip = lead_group in (2, 3)
    mid_run = total_digits > _CARD_MAX_DIGITS or lead_group == 1 or chip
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
            if (
                chip
                and total_digits <= _CARD_MAX_DIGITS
                and start == lead_group + 1
            ):
                chip_groups = re.split(r"[ -]", text)
                if count != 16 or len(chip_groups) != 4 or any(
                    len(group) != 4 for group in chip_groups
                ):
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
    # Context-free acceptance inside a table-like run, when the run's own
    # structure carries the card's identity:
    #
    #   a. the run tiles into known-IIN Luhn card candidates — cards
    #      written back to back (``4111 ... 5500 ...``), not a table,
    #      whose windows only partially overlap and leave cells over.
    #      The tiling is walked from either edge and tolerates exactly
    #      one date-shaped group left over at the far edge (``...
    #      0004 2027`` / ``2027 4111 ... 0004``);
    #   b. the candidate is anchored at the run's first or last group
    #      with exactly one date-shaped group left over and a known
    #      issuer prefix (a year glued to a real card: ``2026 4111
    #      1111 1111 1111``).
    tiled = set()
    tiled_back = set()
    forward_ok = False
    backward_ok = False
    by_start = {}
    by_end = {}
    for candidate in candidates:
        by_start.setdefault(candidate["start"], candidate)
        by_end.setdefault(candidate["end"], candidate)
    # A group begins at 0 or right after a separator; these offsets drive
    # the leftover accounting at both edges.
    group_starts = [0]
    for boundary in boundaries:
        if boundary not in (0, len(raw)):
            group_starts.append(boundary + 1)

    def groups_after(pos):
        return sum(1 for gs in group_starts if gs >= pos)

    def groups_before(pos):
        return sum(1 for gs in group_starts if gs < pos)

    def group_at(pos):
        return re.split(r"[ -]", raw[pos:])[0] if pos < len(raw) else ""

    def group_before(pos):
        start = 0
        for gs in group_starts:
            if gs >= pos:
                break
            start = gs
        return re.split(r"[ -]", raw[start:pos])[0] if pos > start else ""

    at = 0
    while at in by_start:
        tile = by_start[at]
        if not luhn_valid(tile["text"]) or not _has_issuer_prefix(tile["text"]):
            break
        tiled.add(at)
        # A tile ends just before its trailing separator; the next tile
        # starts just after it.
        at = tile["end"] + 1 if tile["end"] < len(raw) else len(raw)
    if (
        len(tiled) >= 2
        and (
            at == len(raw)
            or (
                groups_after(at) == 1
                and _is_date_group(group_at(at))
            )
        )
    ):
        forward_ok = True
    back = len(raw)
    while back in by_end:
        tile = by_end[back]
        if not luhn_valid(tile["text"]) or not _has_issuer_prefix(tile["text"]):
            break
        tiled_back.add(tile["start"])
        back = tile["start"] - 1 if tile["start"] > 0 else 0
    if (
        len(tiled_back) >= 2
        and (
            back == 0
            or (
                groups_before(back) == 1
                and _is_date_group(group_before(back))
            )
        )
    ):
        backward_ok = True
    for candidate in candidates:
        if candidate["ambiguous"] and not _has_card_context(match, candidate):
            anchored = False
            if candidate["start"] == 0 or candidate["end"] == len(raw):
                inside = len(re.split(r"[ -]", candidate["text"]))
                leftover = len(groups) - inside
                # The leftover group must read like a year: that is the
                # evidence it is a date glued to the card, not another
                # cell of the row.
                if leftover == 0:
                    anchored = _has_issuer_prefix(candidate["text"])
                elif leftover == 1:
                    edge = (
                        groups[-1]
                        if candidate["start"] == 0
                        else groups[0]
                    )
                    anchored = (
                        _has_issuer_prefix(candidate["text"])
                        and _is_date_group(edge)
                    )
            in_tiling = (
                forward_ok and candidate["start"] in tiled
            ) or (
                backward_ok and candidate["start"] in tiled_back
            )
            if not in_tiling and not anchored:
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
