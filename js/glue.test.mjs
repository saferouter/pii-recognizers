// Trailing glued numbers (expiry dates, CVVs, issue years, references) used
// to be absorbed by greedy digit-run matches and fail validation with no
// retry, hiding the identifier — or (for UPI/ABHA addresses) matched the
// front of an email hostname. Mirrors tests/test_glue.py.
import test from 'node:test';
import assert from 'node:assert/strict';
import SR from './index.js';

test('a trailing glued number does not hide a payment card', () => {
  for (const [text, match, redacted] of [
    ['card 4111 1111 1111 1111 12/27', '4111 1111 1111 1111', 'card <CREDIT_CARD> 12/27'],
    ['card 4111111111111111 123', '4111111111111111', 'card <CREDIT_CARD> 123'],
    ['card 4111 1111 1111 1111 2027', '4111 1111 1111 1111', 'card <CREDIT_CARD> 2027'],
    ['card 4111 1111 1111 1111 123', '4111 1111 1111 1111', 'card <CREDIT_CARD> 123'],
  ]) {
    const found = SR.detect(text);
    assert.equal(found.length, 1, text);
    assert.equal(found[0].class, 'credit_card');
    assert.equal(found[0].text, match, text);
    assert.equal(found[0].canonical, '4111111111111111', text);
    assert.equal(SR.redact(text), redacted, text);
  }
});

test('an ungrouped glued run is not a card', () => {
  // Without separator boundaries the card prefix cannot be distinguished
  // from the glued digits; no card is reported (a weak bank candidate may
  // claim the run, as before the fix).
  const found = SR.detect('card 41111111111111112027');
  assert.equal(found.length, 1);
  assert.equal(found[0].class, 'bank');
  assert.equal(found[0].strength, 'weak');
});

test('a trailing glued number does not hide an Aadhaar number', () => {
  for (const [text, match, redacted] of [
    ['Aadhaar 2345 6789 0124 2026', '2345 6789 0124', 'Aadhaar <AADHAAR> 2026'],
    ['Aadhaar 2345-6789-0124 2026', '2345-6789-0124', 'Aadhaar <AADHAAR> 2026'],
  ]) {
    const found = SR.detect(text);
    assert.equal(found.length, 1, text);
    assert.equal(found[0].class, 'aadhaar');
    assert.equal(found[0].text, match, text);
    assert.equal(SR.redact(text), redacted, text);
  }
  // An invalid Aadhaar stays rejected even with glue around it (the
  // coincidental Luhn-valid card claim over the whole run predates this
  // fix and is unchanged).
  assert.ok(
    !SR.detect('Aadhaar 2345 6789 0125 2026').some((m) => m.class === 'aadhaar')
  );
});

test('trailing glued numbers do not hide mobile numbers', () => {
  for (const [text, expected] of [
    ['call 9876543210 123', ['mobile', '9876543210']],
    ['call 98765 43210 123', ['mobile', '98765 43210']],
    ['call +91 98765 43210 123', ['mobile91', '+91 98765 43210']],
  ]) {
    const found = SR.detect(text);
    assert.equal(found.length, 1, text);
    assert.deepEqual([found[0].class, found[0].text], expected, text);
  }
});

test('trailing glued numbers do not hide an ABHA number', () => {
  const glued = SR.detect('ABHA 12-3456-7890-1234 5678');
  assert.equal(glued.length, 1);
  assert.equal(glued[0].class, 'abha');
  assert.equal(glued[0].text, '12-3456-7890-1234');
  // The legacy 16-digit form wins over its valid 14-digit prefix.
  const legacy = SR.detect('ABHA 12-3456-7890-1234-56 78');
  assert.equal(legacy.length, 1);
  assert.equal(legacy[0].text, '12-3456-7890-1234-56');
});

test('trailing glued numbers do not hide a Singapore phone number', () => {
  const found = SR.detect('call 8123 4567 1234');
  assert.equal(found.length, 1);
  assert.equal(found[0].class, 'sg_phone');
  assert.equal(found[0].text, '8123 4567');
});

test('a following word does not hide an IBAN', () => {
  for (const [text, match] of [
    ['BE68539007547034 from John', 'BE68539007547034'],
    ['BE68 5390 0754 7034 then pay', 'BE68 5390 0754 7034'],
    ['IBAN DE89 3704 0044 0532 0130 00 paid', 'DE89 3704 0044 0532 0130 00'],
    ['GB82 WEST 1234 5698 7654 32 paid', 'GB82 WEST 1234 5698 7654 32'],
  ]) {
    const found = SR.detect(text);
    assert.equal(found.length, 1, text);
    assert.equal(found[0].class, 'iban');
    assert.equal(found[0].text, match, text);
  }
  // Lowercase input keeps matching, and a wrong country length is not
  // reported even when a longer shape would fit.
  assert.equal(SR.detect('be68539007547034')[0].canonical, 'BE68539007547034');
  assert.deepEqual(SR.detect('DE68539007547034 from John'), []);
});

test('a UPI handle is not reported for the front of an email hostname', () => {
  assert.deepEqual(SR.detect('pay john@gmail.com', { classes: ['upi'] }), []);
  assert.equal(
    SR.redact('pay john@gmail.com', { classes: ['upi'] }),
    'pay john@gmail.com'
  );
  assert.equal(SR.detect('pay john@gmail.com')[0].class, 'email');
  // A real UPI handle without a hostname suffix still matches.
  assert.deepEqual(
    SR.detect('pay priya@okhdfcbank', { classes: ['upi'] }).map((m) => m.text),
    ['priya@okhdfcbank']
  );
  // An ABHA address is not reported inside a dotted hostname either.
  assert.deepEqual(
    SR.detect('mail x@abdm.com', { classes: ['abha_address'] }),
    []
  );
});

test('a card followed by a long glued digit sequence is still detected', () => {
  // The run pattern has no upper length limit: a finite bound would
  // re-hide the card whenever a longer digit sequence follows.
  for (const tail of [
    '12345678901234567890',
    '1234567890123456789012345678901234567890',
  ]) {
    const text = `card 4111 1111 1111 1111 ${tail}`;
    const found = SR.detect(text);
    assert.equal(found.length, 1, text);
    assert.equal(found[0].class, 'credit_card');
    assert.equal(found[0].text, '4111 1111 1111 1111', text);
    assert.equal(found[0].canonical, '4111111111111111', text);
    assert.equal(SR.redact(text), `card <CREDIT_CARD> ${tail}`, text);
  }
  // Ungrouped card prefix with a long glued run: the separator boundary
  // after the card disambiguates the split.
  const ungrouped = SR.detect('card 4111111111111111 12345678901234567890');
  assert.equal(ungrouped.length, 1);
  assert.equal(ungrouped[0].class, 'credit_card');
  assert.equal(ungrouped[0].text, '4111111111111111');
});

test('narrow() must return offsets inside the matched span', () => {
  // Registration is file-local: node --test runs this file in its own
  // process, and the tests here do not pin recognizer counts.
  // `narrowResult` holds match-relative offsets, a non-object error value,
  // or null (the rejection path).
  let narrowResult = null;
  SR.registerRecognizer({
    id: 'narrow_test',
    entityType: 'NARROW_TEST',
    category: 'personal',
    region: 'GLOBAL',
    countries: [],
    sensitivity: 'low',
    description: 'narrow contract probe',
    regex: /NARROWBOOM[0-9]{4}/g,
    placeholder: '<NARROW_TEST>',
    priority: 9999,
    narrow: (raw, match) => {
      if (narrowResult === null || typeof narrowResult === 'string') return narrowResult;
      return { start: match.start + narrowResult.start, end: match.start + narrowResult.end };
    },
  });
  try {
    // Valid narrowing keeps the span inside the match.
    narrowResult = { start: 0, end: 10 };
    const ok = SR.detect('x NARROWBOOM1234 y');
    assert.deepEqual(ok.map((m) => [m.class, m.text]), [['narrow_test', 'NARROWBOOM']]);

    const text = 'x NARROWBOOM1234 y';
    for (const bad of [
      { start: 0, end: 999 },
      { start: -3, end: 10 },
      { start: 2, end: 2 },
      { start: '0', end: 10 },
      'NARROWBOOM1234',
      null,
    ]) {
      narrowResult = bad;
      if (bad === null) {
        // A falsy return is the documented rejection path, not an error.
        assert.deepEqual(SR.detect(text), [], JSON.stringify(bad));
      } else {
        assert.throws(
          () => SR.detect(text),
          TypeError,
          JSON.stringify(bad)
        );
      }
    }
  } finally {
    narrowResult = null;
  }
});

test('an Aadhaar number wins over the Singapore phone shape', () => {
  // `834567890123` is Verhoeff-valid and starts with 8, so the SG phone
  // shape (6/8/9 + 7 digits) also fits its first 8 digits. The checksum
  // wins: the whole Aadhaar is reported and redacted, not a cut phone.
  const text = 'call 8345 6789 0123';
  const found = SR.detect(text);
  assert.deepEqual(found.map((m) => [m.class, m.text]), [['aadhaar', '8345 6789 0123']]);
  assert.equal(SR.redact(text), 'call <AADHAAR>');
  // Without a valid checksum the phone shape still claims the run.
  const phone = SR.detect('call 8123 4567 2026');
  assert.deepEqual(phone.map((m) => [m.class, m.text]), [['sg_phone', '8123 4567']]);
});

test('an Aadhaar number starting mid-run is not cut into a phone', () => {
  // The run starts with a non-phone digit, so the SG phone regex matches
  // only `6789 0124` and its checksum test used to see just those 8
  // digits — the Aadhaar was cut mid-run. The enclosing run is 12 digits
  // and Verhoeff-valid, so the whole number is reported.
  for (const [text, match, redacted] of [
    ['Aadhaar 2345 6789 0124 phone', '2345 6789 0124', 'Aadhaar <AADHAAR> phone'],
    ['Aadhaar 2345-6789-0124 phone', '2345-6789-0124', 'Aadhaar <AADHAAR> phone'],
  ]) {
    const found = SR.detect(text);
    assert.deepEqual(found.map((m) => [m.class, m.text]), [['aadhaar', match]]);
    assert.equal(found[0].canonical, '234567890124');
    assert.equal(SR.redact(text), redacted);
  }
  // Without a valid checksum the mid-run phone candidate stays.
  const phone = SR.detect('call 2345 6789 2026');
  assert.deepEqual(phone.map((m) => [m.class, m.text]), [['sg_phone', '6789 2026']]);
});

test('a 19-digit card is not cut short by its valid 16-digit prefix', () => {
  // `4111111111111111003` passes Luhn as a whole AND its first 16 digits
  // pass Luhn; the whole run must be reported.
  const text = 'card 4111 1111 1111 1111 003';
  const found = SR.detect(text);
  assert.deepEqual(found.map((m) => [m.class, m.text]), [['credit_card', '4111 1111 1111 1111 003']]);
  assert.equal(found[0].canonical, '4111111111111111003');
  assert.equal(SR.redact(text), 'card <CREDIT_CARD>');
  // A shorter glued number that does not extend the Luhn-valid run is
  // still left in place (shortest-first on the full-run reject).
  const cvv = SR.detect('card 4111 1111 1111 1111 123');
  assert.deepEqual(cvv.map((m) => m.text), ['4111 1111 1111 1111']);
});

test('a card is detected after a preceding number', () => {
  const text = 'ref 9876543210123456 4111 1111 1111 1111';
  const found = SR.detect(text);
  assert.ok(found.some((m) => m.class === 'credit_card' && m.text === '4111 1111 1111 1111'), JSON.stringify(found));
  const card = found.find((m) => m.class === 'credit_card');
  assert.equal(text.slice(card.start, card.end), '4111 1111 1111 1111');
  assert.equal(SR.redact(text).includes('<CREDIT_CARD>'), true);
});

test('a card behind a short preceding number is not missed', () => {
  // The run holds 17 digits: the whole run fails Luhn, and short runs
  // used to consider only prefixes from position 0 — the card starts at
  // a group boundary, so it was missed (or the run went to a weak bank
  // claim). A lone-digit leading group cannot begin a card, so card-sized
  // group-aligned spans may now start after it, earliest start then
  // shortest.
  for (const [text, match, redacted] of [
    ['2 4111 1111 1111 1111', '4111 1111 1111 1111', '2 <CREDIT_CARD>'],
    ['card 2 4111 1111 1111 1111', '4111 1111 1111 1111', 'card 2 <CREDIT_CARD>'],
  ]) {
    const found = SR.detect(text);
    assert.deepEqual(found.map((m) => [m.class, m.text]), [['credit_card', match]], text);
    assert.equal(found[0].canonical, '4111111111111111', text);
    assert.equal(SR.redact(text), redacted, text);
  }
  // Checksum beats shape: the Luhn-valid group-aligned span wins over the
  // bank-context run (same precedent as Aadhaar over sg_phone). The
  // long-run control `ref 9876543210123456 4111 1111 1111 1111` and the
  // whole-19-digit-run control `card 4111 1111 1111 1111 003` are pinned
  // above and unchanged.
  assert.deepEqual(
    SR.detect('bank account 2 4111 1111 1111 1111').map((m) => [m.class, m.text]),
    [['credit_card', '4111 1111 1111 1111']]
  );
});

test('rows of four-digit table cells are not payment cards', () => {
  // Ten 4-digit cells are a 40-digit run, and every card-sized 4-4-4-4
  // window passes Luhn about one time in ten: before the table guard,
  // ~50% of such rows reported a card.
  for (const text of [
    '0204 0165 5431 6349 9100 1124 4958 5483 5961 7834',
    '9549 5468 6672 6569 6234 1612 9290 7674 4570 7256',
    '9999 1234 4111 1111 1111 1111 2027 5678',
    '0204-0165-5431-6349-9100-1124-4958-5483-5961-7834',
  ]) {
    assert.ok(
      !SR.detect(text).some((m) => m.class === 'credit_card'),
      text
    );
  }
  // Card context still resolves an ambiguous uniform row.
  const labelled = SR.detect('card 4111 1111 1111 1111 2027');
  assert.deepEqual(
    labelled.map((m) => [m.class, m.text]),
    [['credit_card', '4111 1111 1111 1111']]
  );
  // A short glued CVV is a nested span, not a sliding table window: no
  // label is needed to disambiguate it.
  const cvv = SR.detect('4111 1111 1111 1111 123');
  assert.deepEqual(
    cvv.map((m) => [m.class, m.text]),
    [['credit_card', '4111 1111 1111 1111']]
  );
});

test('a real card beside other numbers is found without the word card', () => {
  // The table guard made every window of a uniform run ambiguous, which
  // also hid real cards sitting next to other numbers. The run's own
  // structure carries the card's identity in three shapes:
  for (const [text, match] of [
    // a year glued in front — the card is anchored at the run's end and
    // only the year group is left over;
    ['2026 4111 1111 1111 1111', '4111 1111 1111 1111'],
    // the same with the year trailing — the card is anchored at the run's
    // start;
    ['4111 1111 1111 1111 2027', '4111 1111 1111 1111'],
    // cards written back to back — the run tiles completely into
    // issuer-prefixed Luhn cards, which no sliding table window does;
    // one span per run, so the first card is the one reported;
    ['4111 1111 1111 1111 5500 0000 0000 0004', '4111 1111 1111 1111'],
    // the year may sit at the far edge of a tiled run, in either
    // position: two cards plus a date.
    ['4111 1111 1111 1111 5500 0000 0000 0004 2027', '4111 1111 1111 1111'],
    ['2027 4111 1111 1111 1111 5500 0000 0000 0004', '4111 1111 1111 1111'],
    // an expiry glued to the card reads as a date too — month-first
    // MMYY, alone or at a tiled run's edge;
    ['4111 1111 1111 1111 1228', '4111 1111 1111 1111'],
    ['4111 1111 1111 1111 5500 0000 0000 0004 1228', '4111 1111 1111 1111'],
    // a short reference chip in front — chip-created starts are held to
    // a full 16-digit 4-4-4-4 card so the ABHA family keeps its spans.
    ['12 4111 1111 1111 1111', '4111 1111 1111 1111'],
  ]) {
    const found = SR.detect(text);
    assert.deepEqual(found.map((m) => [m.class, m.text]), [['credit_card', match]], text);
    assert.equal(found[0].canonical, '4111111111111111', text);
  }
  // The issuer prefix is part of the evidence: an anchored window whose
  // leading digits name no issuer stays suppressed, and so does a card
  // with more than one group left over on its side of the run — two junk
  // cells read as a table row, one glued year does not.
  assert.ok(
    !SR.detect('9999 1234 4111 1111 1111 1111').some((m) => m.class === 'credit_card'),
    'a card-like window behind two junk cells is not vouched by its prefix alone'
  );
  // The leftover group must read like a date: that is the evidence it is
  // a card's year or month-first expiry, not another cell of the row. A
  // random 4-digit leftover would otherwise make five uniform cells read
  // as a card whenever one window passes Luhn (measured ~5% of such runs
  // before the date shape, ~0.5% after — an expiry's month range is the
  // wider of the two shapes).
  for (const text of [
    '4111 1111 1111 1111 5678',
    '6011 1111 1111 1111 8888',
  ]) {
    assert.ok(
      !SR.detect(text).some((m) => m.class === 'credit_card'),
      text
    );
  }
  // And the two-card tiling never rescues a table row: a partial tiling
  // (one Luhn-valid tile, one not) is exactly the sliding-window shape.
  assert.ok(
    !SR.detect('4111 1111 1111 1111 1111 1111 1111 1111').some((m) => m.class === 'credit_card'),
    'eight identical groups are a table, not two cards'
  );
});

test('bank context keeps phone narrows from splitting an account run', () => {
  // `9876543210 1234` is one bank-shaped run: mobile, mobile91 and the
  // NANP phone shape decline it when bank context names it AND the run
  // holds more digits than the phone, so the bank recognizer claims the
  // run whole under the default scope and the India scope alike (the
  // NANP claim over the first 10 digits used to pre-empt it under the
  // default scope). Under the US scope no bank recognizer can match the
  // spaced run, so nothing claims — the context still rules out a phone.
  const found = SR.detect('bank account 9876543210 1234');
  assert.deepEqual(found.map((m) => [m.class, m.text]), [['bank', '9876543210 1234']]);
  assert.deepEqual(
    SR.detect('bank account 9876543210 1234', { countries: ['IN'] }).map((m) => [m.class, m.text]),
    [['bank', '9876543210 1234']]
  );
  assert.deepEqual(
    SR.detect('bank account 9876543210 1234', { countries: ['US'] }),
    []
  );
  // A run that is exactly the phone's length cannot be split: mobile
  // keeps it, as pinned by the cross-class claiming tests.
  assert.deepEqual(
    SR.detect('bank account 9876543210').map((m) => [m.class, m.text]),
    [['mobile', '9876543210']]
  );
  // Phone detection away from bank context is unchanged.
  assert.deepEqual(
    SR.detect('call 9876543210 123').map((m) => [m.class, m.text]),
    [['mobile', '9876543210']]
  );
  // The NANP recognizer keeps the pinned glued-pair behaviour: both
  // numbers of `call 9876543210 9876543210` stay detected.
  assert.deepEqual(
    SR.detect('call 9876543210 9876543210').map((m) => m.text),
    ['9876543210', '9876543210']
  );
});
test('the first number of a glued run wins and the rest stays detected', () => {
  // A separator-glued pair of phones: the old guard missed the first one
  // entirely. Both numbers are still detected; the second was and remains
  // a US-phone-shape claim under the global scope.
  const found = SR.detect('call 9876543210 9876543210');
  assert.deepEqual(
    found.map((m) => m.text),
    ['9876543210', '9876543210']
  );
});
