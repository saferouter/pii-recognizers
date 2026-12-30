// Card-recognizer accuracy over the hand-labelled synthetic corpus
// (evaluation/card_corpus.json). The corpus labels the credit_card spans
// the recognizer is expected to find (positives) and documents that carry
// none (negatives). These tests pin the invariants the accuracy
// measurement reports: every labelled span is found (recall 1.0) and no
// unlabelled document yields a credit_card detection (false positives 0).
// The corpus is synthetic; the rates pinned here are synthetic-corpus
// rates, not real-world accuracy.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const ROOT = path.resolve(import.meta.dirname, '..');
require(path.join(ROOT, 'js', 'pii-recognizers.global.js'));
const SR = globalThis.SR;

const CLASS = 'credit_card';
const corpus = JSON.parse(
  fs.readFileSync(path.join(ROOT, 'evaluation', 'card_corpus.json'), 'utf8'),
);

const cardSpans = (text) => SR.detect(text)
  .filter((m) => m.class === CLASS)
  .map((m) => `${m.start}:${m.end}`);

test('the corpus covers the expiry-context scenarios in both directions', () => {
  assert.equal(corpus.measured_class, CLASS);
  assert.ok(corpus.documents.length >= 20);
  const categories = new Set(corpus.documents.map((d) => d.category));
  for (const required of [
    'expiry-context', 'beside-numbers', 'transaction-line', 'formatting',
    'issuer-prefixes', 'banking-tables', 'expiry-lookalikes', 'references',
  ]) {
    assert.ok(categories.has(required), `missing category: ${required}`);
  }
  const positives = corpus.documents.filter((d) => d.labels.length > 0);
  const negatives = corpus.documents.filter((d) => d.labels.length === 0);
  assert.ok(positives.length >= 10, 'at least ten labelled positives');
  assert.ok(negatives.length >= 10, 'at least ten labelled negatives');
});

test('every positive label is found (synthetic recall 1.0)', () => {
  const missed = [];
  for (const doc of corpus.documents) {
    for (const label of doc.labels) {
      if (label.class !== CLASS) continue;
      const spans = cardSpans(doc.text);
      if (!spans.includes(`${label.start}:${label.end}`)) {
        missed.push({ id: doc.id, surface: label.surface });
      }
    }
  }
  assert.deepEqual(missed, [], 'false negatives');
});

test('no negative document yields a card (synthetic false positives 0)', () => {
  const flagged = [];
  for (const doc of corpus.documents) {
    if (doc.labels.length > 0) continue;
    const spans = cardSpans(doc.text);
    if (spans.length > 0) flagged.push({ id: doc.id, spans });
  }
  assert.deepEqual(flagged, [], 'false positives');
});

test('random digit runs stay below the measured exposure', () => {
  // The measured exposure on uniformly random 4-digit groups (seed
  // 20261222): 0.77% of five-group runs, 0.00% beyond. The bound pins a
  // regression to the pre-date-shape rate (5.4%), not a real-world rate.
  let seed = 20261222;
  const rnd = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };
  const group = () => String(Math.floor(rnd() * 10000)).padStart(4, '0');
  let hits = 0;
  const N = 3000;
  for (let i = 0; i < N; i++) {
    const run = Array.from({ length: 5 }, group).join(' ');
    if (SR.detect(run).some((m) => m.class === CLASS)) hits += 1;
  }
  assert.ok(hits / N <= 0.02, `five-group exposure regressed: ${(hits / N * 100).toFixed(2)}%`);
});
