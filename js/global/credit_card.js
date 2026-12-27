import { asciiDigits } from '../core/normalization.js';
import { candidateSpans, digitCount, runBoundaries } from '../core/digit-runs.js';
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
//   2. short runs keep prefix candidates, shortest first (a trailing
//      glued number must not extend the card);
//   3. only runs longer than 19 digits consider mid-run starts (earliest
//      start first, then shortest) so a preceding number cannot hide the
//      card — restricting mid-run starts to long runs keeps coincidental
//      Luhn spans from surfacing inside other identifiers.
const CARD_MIN_DIGITS = 13;
const CARD_MAX_DIGITS = 19;

function narrowCard(raw, match) {
  const totalDigits = digitCount(raw, 0, raw.length);
  // 1. The whole run, when it is card-sized and Luhn-valid.
  if (totalDigits >= CARD_MIN_DIGITS && totalDigits <= CARD_MAX_DIGITS && luhnValid(raw)) {
    return { start: match.start, end: match.end };
  }
  if (totalDigits > CARD_MAX_DIGITS) {
    // 3. Long run: every card-sized sub-span between group boundaries,
    //    earliest start first then shortest. Starts sit after a separator,
    //    ends immediately before one (or at the run end).
    const starts = [0];
    const ends = [];
    for (const boundary of runBoundaries(raw)) {
      if (boundary !== 0 && boundary !== raw.length) {
        starts.push(boundary + 1);
        ends.push(boundary);
      }
    }
    ends.push(raw.length);
    ends.sort((a, b) => a - b);
    // Both arrays ascend: one forward pointer per outer step keeps the
    // scan linear in the run length.
    let firstEnd = 0;
    for (let s = 0; s < starts.length; s += 1) {
      while (firstEnd < ends.length && ends[firstEnd] <= starts[s]) firstEnd += 1;
      for (let e = firstEnd; e < ends.length; e += 1) {
        const count = digitCount(raw, starts[s], ends[e]);
        if (count > CARD_MAX_DIGITS) break;
        if (count < CARD_MIN_DIGITS) continue;
        const text = match.text.slice(match.start + starts[s], match.start + ends[e]);
        if (luhnValid(text)) {
          return { start: match.start + starts[s], end: match.start + ends[e] };
        }
      }
    }
    return null;
  }
  // 2. Short run: card-length prefixes ending at a group boundary,
  //    shortest first.
  for (const [from, to] of candidateSpans(raw, 0, CARD_MIN_DIGITS, CARD_MAX_DIGITS)) {
    const text = match.text.slice(match.start + from, match.start + to);
    if (luhnValid(text)) {
      return { start: match.start + from, end: match.start + to };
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
