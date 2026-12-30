import { CONTEXT_WINDOW, hasKeywordMatch } from '../core/context.js';
import { asciiDigits } from '../core/normalization.js';
import { digitCount, runBoundaries } from '../core/digit-runs.js';
import { registerRecognizer } from '../registry/registry.js';

export function luhnValid(value) {
  const digits = asciiDigits(value);
  if (!digits) return false;
  let total = 0;
  for (let i = 0; i < digits.length; i += 1) {
    let d = Number(digits[digits.length - 1 - i]);
    if (i % 2 === 1) {
      d *= 2;
      if (d > 9) d -= 9;
    }
    total += d;
  }
  return total % 10 === 0;
}

// The regex consumes the whole digit run (13+ digits, separators allowed
// between digits, run-maximal, no upper length limit — the single greedy
// repetition scans linearly, like the bank pattern) instead of stopping
// before a following number: `4111 1111 1111 1111 12/27` used to either
// absorb the expiry into an 18-digit match (Luhn fails) or miss the card
// outright, and a finite bound would re-hide the card whenever a longer
// digit sequence follows. The `narrow` hook re-finds the card inside the
// run. Candidate order:
//   1. the whole run, when it holds at most 19 digits — a grouped
//      4-4-4-4-3 card whose first 16 digits also pass Luhn must not be cut
//      short;
//   2. card-sized sub-spans between group boundaries, earliest start
//      first then shortest — a short preceding number
//      (`2 4111 1111 1111 1111`) used to hide the card because short
//      runs only considered prefixes from position 0. Candidates stay
//      group-aligned, card-sized (13–19 digits ending at a group
//      boundary) and Luhn-checked, and whole-run-first above keeps a
//      valid card from being cut short. Mid-run starts stay restricted
//      to runs that cannot themselves be one card: longer than 19
//      digits, or led by a single-digit group — no card grouping starts
//      with a lone digit, and the whole-run Luhn check above already
//      ruled position 0 out. Other short runs (the legacy 2-4-4-4-2
//      ABHA form, batch references) keep prefix-only candidates, so a
//      coincidental Luhn span cannot surface inside them.
//
// A long numeric table row is the other edge of the same coin: ten 4-digit
// cells separated by spaces are one 40-digit run, and every 4-cell window
// (4-4-4-4) passes Luhn about one time in ten — so ~50% of such rows used
// to report a payment card. Candidates must therefore also have a card
// layout (ungrouped, 4-4-4-4 with an optional short final group, or the
// 4-6-4 / 4-6-5 Amex/Diners shapes). A run of five or more equal-sized
// groups is treated as table-like, and a candidate that partially overlaps
// another card-layout candidate is ambiguous; either needs nearby card
// context (`card`, `visa`, ...) to be accepted — except where the run's
// own structure carries the card's identity: a candidate whose leading
// digits are a known issuer number (IIN) is accepted without context when
// the run is a row of cards, not a table — walked from either edge, the
// known-IIN Luhn candidates tile it with at most one date-shaped group
// left over at the far edge (cards written back to back, with or without
// a year glued on) — or when the candidate is anchored at the run's edge
// with a known issuer prefix and exactly one date-shaped group left over
// (a year glued to a real card: `2026 4111 1111 1111 1111`). The date
// shape is what separates a glued date from another table cell; without
// it, every five-cell run holding one Luhn-valid window would read as a
// card. Nested candidates (a card plus a short glued CVV/expiry) are not
// ambiguous, and the pinned cases with a distinct neighbouring number
// stay unambiguous.
const CARD_MIN_DIGITS = 13;
const CARD_MAX_DIGITS = 19;
const CARD_CONTEXT_KEYWORDS = Object.freeze([
  'card', 'credit card', 'debit card', 'creditcard',
  'visa', 'mastercard', 'amex', 'american express',
  'discover', 'rupay', 'diners', 'jcb', 'maestro', 'unionpay',
]);

// Whether the candidate's leading digits name a card issuer (IIN/BIN):
// Visa, Mastercard, Amex, Diners, Discover, JCB or UnionPay. Maestro and
// the other regional ranges are deliberately absent — they would sweep
// most random leading digits back in and reopen the numeric-table noise.
function hasIssuerPrefix(text) {
  const d = [];
  for (let i = 0; i < text.length && d.length < 4; i += 1) {
    const c = text[i];
    if (c >= '0' && c <= '9') d.push(c);
    else break; // the leading group ends at the first separator
  }
  if (!d.length) return false;
  if (d[0] === '4') return true; // Visa
  const two = Number(d.slice(0, 2).join(''));
  if (two === 34 || two === 37) return true; // Amex
  if (two === 36 || two === 38) return true; // Diners Club
  if (two === 62) return true; // UnionPay
  if (two === 65) return true; // Discover
  if (two >= 51 && two <= 55) return true; // Mastercard
  const three = Number(d.slice(0, 3).join(''));
  if (three >= 644 && three <= 649) return true; // Discover
  if (three >= 300 && three <= 305) return true; // Diners Club
  const four = Number(d.slice(0, 4).join(''));
  if (four >= 2221 && four <= 2720) return true; // Mastercard
  if (four >= 3528 && four <= 3589) return true; // JCB
  return false;
}

// A lone group left over at a run's edge counts as a card's date context
// only when it reads like a date: a year (19xx/20xx) or a month-first
// expiry (MMYY, month 01-12 — `1228` is a card's 12/28). Any other
// 4-digit shape is indistinguishable from another cell of a table row.
const YEAR_GROUP = /^(?:19|20)\d{2}$/;
const EXPIRY_GROUP = /^(?:0[1-9]|1[0-2])\d{2}$/;
const isDateGroup = (group) => YEAR_GROUP.test(group) || EXPIRY_GROUP.test(group);

// Whether a candidate span is formatted like a card number rather than a
// slice out of a generic digit run: ungrouped, grouped in fours with an
// optional final group of 1-4 digits, or the 4-6-4 / 4-6-5 card shapes.
function hasCardLayout(text) {
  const groups = text.split(/[ -]/);
  if (groups.length === 1) return true;
  if (groups.length === 3 && groups[0].length === 4 && groups[1].length === 6
      && (groups[2].length === 4 || groups[2].length === 5)) {
    return true;
  }
  const last = groups[groups.length - 1].length;
  return last >= 1 && last <= 4 && groups.slice(0, -1).every((g) => g.length === 4);
}

function hasCardContext(match, candidate) {
  const start = Math.max(0, match.start + candidate.start - CONTEXT_WINDOW);
  const end = Math.min(match.text.length, match.start + candidate.end + CONTEXT_WINDOW);
  return hasKeywordMatch(CARD_CONTEXT_KEYWORDS, match.text.slice(start, end));
}

function narrowCard(raw, match) {
  const totalDigits = digitCount(raw, 0, raw.length);
  // 1. The whole run, when it is card-sized and Luhn-valid.
  if (totalDigits >= CARD_MIN_DIGITS && totalDigits <= CARD_MAX_DIGITS && luhnValid(raw)) {
    return { start: match.start, end: match.end };
  }
  // 2. Every card-sized sub-span between group boundaries, earliest start
  //    first then shortest. Starts sit at 0 or after a separator, ends
  //    immediately before one (or at the run end) — mid-run starts only
  //    where the run cannot itself be a single card: longer than 19
  //    digits, or led by a short group no card grouping begins with (a
  //    lone digit, or the 2-3 digit reference chip `12 4111 1111 1111
  //    1111`). A chip-created start is held to a full 16-digit 4-4-4-4
  //    card — the legacy ABHA family (2-4-4-4-2/2-4-4-4) shares that
  //    leading shape, and its trailing groups belong to the ABHA number,
  //    not to a 14-digit card slice.
  const boundaries = runBoundaries(raw);
  const starts = [0];
  const ends = [];
  const leadGroup = boundaries[1] || 0; // position of the first separator = leading group length
  const chip = leadGroup === 2 || leadGroup === 3;
  const midRun = totalDigits > CARD_MAX_DIGITS || leadGroup === 1 || chip;
  for (const boundary of boundaries) {
    if (boundary === 0 || boundary === raw.length) continue;
    if (midRun) starts.push(boundary + 1);
    ends.push(boundary);
  }
  ends.push(raw.length);
  ends.sort((a, b) => a - b);
  const groups = raw.split(/[ -]/);
  const uniformRun = groups.length >= 5
    && groups.every((group) => group.length === groups[0].length);
  const candidates = [];
  // Both arrays ascend: one forward pointer per outer step keeps the
  // scan linear in the run length.
  let firstEnd = 0;
  for (let s = 0; s < starts.length; s += 1) {
    while (firstEnd < ends.length && ends[firstEnd] <= starts[s]) firstEnd += 1;
    for (let e = firstEnd; e < ends.length; e += 1) {
      const count = digitCount(raw, starts[s], ends[e]);
      if (count > CARD_MAX_DIGITS) break;
      if (count < CARD_MIN_DIGITS) continue;
      const text = raw.slice(starts[s], ends[e]);
      if (!hasCardLayout(text)) continue;
      if (chip && totalDigits <= CARD_MAX_DIGITS && starts[s] === leadGroup + 1) {
        const chipGroups = text.split(/[ -]/);
        if (count !== 16 || chipGroups.length !== 4
            || chipGroups.some((g) => g.length !== 4)) continue;
      }
      candidates.push({
        start: starts[s],
        end: ends[e],
        text,
        ambiguous: uniformRun,
      });
    }
  }
  // Partial overlaps are sliding windows through the same table-like run;
  // containment (a card plus a glued CVV/expiry) is not ambiguous.
  for (let i = 0; i < candidates.length; i += 1) {
    for (let j = i + 1; j < candidates.length; j += 1) {
      if (candidates[j].start >= candidates[i].end) break;
      if (candidates[j].start > candidates[i].start
          && candidates[j].end > candidates[i].end) {
        candidates[i].ambiguous = true;
        candidates[j].ambiguous = true;
      }
    }
  }
  // Context-free acceptance inside a table-like run, when the run's own
  // structure carries the card's identity:
  //   a. the run tiles into known-IIN Luhn card candidates — cards written
  //      back to back (`4111 ... 5500 ...`), not a table, whose windows
  //      only partially overlap and leave cells over. The tiling is walked
  //      from either edge and tolerates exactly one date-shaped group left
  //      over at the far edge (`... 0004 2027` / `2027 4111 ... 0004`);
  //   b. the candidate is anchored at the run's first or last group with
  //      exactly one date-shaped group left over and a known issuer prefix
  //      (a year glued to a real card: `2026 4111 1111 1111 1111`).
  const tiled = new Set();
  const tiledBack = new Set();
  let forwardOk = false;
  let backwardOk = false;
  {
    const byStart = new Map();
    const byEnd = new Map();
    for (const candidate of candidates) {
      if (!byStart.has(candidate.start)) byStart.set(candidate.start, candidate);
      if (!byEnd.has(candidate.end)) byEnd.set(candidate.end, candidate);
    }
    // A group begins at 0 or right after a separator; these offsets drive
    // the leftover accounting at both edges.
    const groupStarts = [0];
    for (const boundary of boundaries) {
      if (boundary !== 0 && boundary !== raw.length) groupStarts.push(boundary + 1);
    }
    const groupsAfter = (pos) => groupStarts.reduce((n, gs) => n + (gs >= pos ? 1 : 0), 0);
    const groupsBefore = (pos) => groupStarts.reduce((n, gs) => n + (gs < pos ? 1 : 0), 0);
    const groupAt = (pos) => raw.slice(pos).split(/[ -]/)[0] || '';
    const groupBefore = (pos) => {
      let start = 0;
      for (const gs of groupStarts) {
        if (gs >= pos) break;
        start = gs;
      }
      return raw.slice(start, pos).split(/[ -]/)[0] || '';
    };
    let at = 0;
    while (byStart.has(at)) {
      const tile = byStart.get(at);
      if (!luhnValid(tile.text) || !hasIssuerPrefix(tile.text)) break;
      tiled.add(at);
      // A tile ends just before its trailing separator; the next tile
      // starts just after it.
      at = tile.end < raw.length ? tile.end + 1 : raw.length;
    }
    if (tiled.size >= 2
        && (at === raw.length
            || (groupsAfter(at) === 1 && isDateGroup(groupAt(at))))) {
      forwardOk = true;
    }
    let back = raw.length;
    while (byEnd.has(back)) {
      const tile = byEnd.get(back);
      if (!luhnValid(tile.text) || !hasIssuerPrefix(tile.text)) break;
      tiledBack.add(tile.start);
      back = tile.start > 0 ? tile.start - 1 : 0;
    }
    if (tiledBack.size >= 2
        && (back === 0
            || (groupsBefore(back) === 1 && isDateGroup(groupBefore(back))))) {
      backwardOk = true;
    }
  }
  for (const candidate of candidates) {
    if (candidate.ambiguous && !hasCardContext(match, candidate)) {
      let anchored = false;
      if (candidate.start === 0 || candidate.end === raw.length) {
        const leftover = groups.length - candidate.text.split(/[ -]/).length;
        // The leftover group must read like a date — a year or a
        // month-first expiry: that is the evidence
        // it is a date glued to the card, not another cell of the row.
        if (leftover === 0) {
          anchored = hasIssuerPrefix(candidate.text);
        } else if (leftover === 1) {
          const edge = candidate.start === 0
            ? groups[groups.length - 1]
            : groups[0];
          anchored = hasIssuerPrefix(candidate.text) && isDateGroup(edge);
        }
      }
      const inTiling = (forwardOk && tiled.has(candidate.start))
        || (backwardOk && tiledBack.has(candidate.start));
      if (!inTiling && !anchored) continue;
    }
    if (luhnValid(candidate.text)) {
      return {
        start: match.start + candidate.start,
        end: match.start + candidate.end,
      };
    }
  }
  return null;
}

registerRecognizer({
  id: 'credit_card',
  entityType: 'CREDIT_CARD',
  category: 'financial',
  region: 'GLOBAL',
  countries: [],
  sensitivity: 'high',
  description: 'Payment card number (Luhn checked)',
  regex: /(?<![A-Za-z0-9])(?<![0-9][ -])[0-9](?:[ -]?[0-9]){12,}(?![ -]?[0-9])(?![A-Za-z0-9])/g,
  placeholder: '<CREDIT_CARD>',
  priority: 20,
  checksumValidated: true,
  aliases: ['creditcard'],
  validator: luhnValid,
  canonicalizer: asciiDigits,
  narrow: narrowCard,
});
