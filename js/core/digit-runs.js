// Helpers for digit-run recognizers.
//
// Several number patterns (payment cards, Aadhaar, mobiles, ...) match a
// whole run of digits separated by single spaces or hyphens, while the
// identifier itself is a shorter prefix of that run: a trailing glued
// number (expiry `12/27`, CVV `123`, issue year `2027`) used to be absorbed
// by the greedy match and fail validation, with no retry — the identifier
// was reported as missed.
//
// The recognizer regex now consumes the whole run (run-maximal, guarded by
// `(?![ -]?[0-9])`), and its `narrow` hook re-finds the identifier inside
// the run with these helpers: candidate spans start at the run start and
// end at a group boundary (immediately before a separator, or at the run
// end), so the separator structure of the text disambiguates the split.

/**
 * Boundary offsets of a matched run: 0, the index of every separator
 * character, and the run length. A candidate span may end at any of these
 * (exclusive), i.e. immediately before a separator or at the run end.
 */
export function runBoundaries(run) {
  const bounds = [0];
  for (let i = 0; i < run.length; i += 1) {
    if (/[\s-]/.test(run[i])) bounds.push(i);
  }
  bounds.push(run.length);
  return bounds;
}

/** Number of ASCII digits in `run[from, to)`. */
export function digitCount(run, from, to) {
  let count = 0;
  for (let i = from; i < to; i += 1) {
    if (run[i] >= '0' && run[i] <= '9') count += 1;
  }
  return count;
}

/**
 * Bounds of the digit run enclosing `text[start, end)`: expanded left over
 * contiguous digits and over `space/hyphen + digit` pairs, and right the
 * same way. Runs are groups joined by single spaces or hyphens, like the
 * recognizer regexes see them — other whitespace (a newline, a tab)
 * separates numbers, so it bounds the run. Recognizer hooks use the
 * bounds to reason about the whole run a match sits in (e.g. to decline when the enclosing run is a checksum-valid
 * identifier, or when a longer account run is named by context), not just
 * about the matched substring.
 */
export function runBounds(text, start, end) {
  let runStart = start;
  let runEnd = end;
  // Each step strictly extends one bound, so the loop runs to a fixpoint:
  // expand over digits and over separator+digit pairs until neither side
  // can move. A single pass is not enough — a start inside a group lands
  // on a digit after a separator step and must keep expanding left.
  for (;;) {
    if (runStart > 0 && /\d/.test(text[runStart - 1])) {
      runStart -= 1;
    } else if (
      runStart >= 2
      && /[ -]/.test(text[runStart - 1])
      && /\d/.test(text[runStart - 2])
    ) {
      runStart -= 2;
    } else if (runEnd < text.length && /\d/.test(text[runEnd])) {
      runEnd += 1;
    } else if (
      runEnd + 1 < text.length
      && /[ -]/.test(text[runEnd])
      && /\d/.test(text[runEnd + 1])
    ) {
      runEnd += 2;
    } else {
      return { runStart, runEnd };
    }
  }
}

/**
 * Candidate sub-spans `[relativeStart, relativeEnd]` of a matched run that
 * start at `from` and end at a group boundary, holding between `minLength`
 * and `maxLength` digits, ordered by the caller's preference:
 * `longestFirst` prefers longer candidates (classes whose longer form
 * subsumes a shorter valid prefix, e.g. the 16-digit ABHA form over its
 * 14-digit prefix); the default prefers the shortest (a trailing glued
 * number must never extend the match past the identifier).
 */
export function candidateSpans(run, from, minLength, maxLength, longestFirst = false) {
  const bounds = runBoundaries(run);
  // Prefix digit counts at every character position, computed once, so the
  // candidate scan stays linear in the run length even for giant runs.
  const digitsAt = new Uint32Array(run.length + 1);
  for (let i = 0; i < run.length; i += 1) {
    digitsAt[i + 1] = digitsAt[i] + (run[i] >= '0' && run[i] <= '9' ? 1 : 0);
  }
  const spans = [];
  for (const end of bounds) {
    if (end <= from) continue;
    const count = digitsAt[end] - digitsAt[from];
    if (count >= minLength && count <= maxLength) {
      spans.push([from, end, count]);
    }
  }
  spans.sort((a, b) =>
    longestFirst
      ? b[2] - a[2] || a[0] - b[0] || a[1] - b[1]
      : a[2] - b[2] || a[0] - b[0] || a[1] - b[1]
  );
  return spans;
}
