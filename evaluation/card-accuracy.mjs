// Card-recognizer accuracy over the hand-labelled synthetic corpus
// (evaluation/card_corpus.json): precision, recall, false-positive and
// false-negative rates per corpus category for the credit_card class.
//
// The corpus is synthetic and hand-labelled; every rate printed here is a
// synthetic-corpus rate, not a real-world accuracy estimate. Statistical
// false-positive exposure on random digit runs is reported separately
// (seeded, reproducible) because a labelled corpus cannot be random by
// construction.
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const here = path.dirname(fileURLToPath(import.meta.url));
require(path.join(here, '..', 'js', 'pii-recognizers.global.js'));
const SR = globalThis.SR;
const corpus = JSON.parse(fs.readFileSync(path.join(here, 'card_corpus.json'), 'utf8'));
const CLASS = corpus.measured_class;

const predictions = (text) => SR.detect(text)
  .filter((m) => m.class === CLASS)
  .map((m) => ({ start: m.start, end: m.end, text: m.text }));

// Exact-span, exact-class matching (the corpus labels the card spans the
// recognizer is expected to return).
function measure(doc) {
  const preds = predictions(doc.text);
  const labels = doc.labels.filter((l) => l.class === CLASS);
  const key = (s) => `${s.start}:${s.end}`;
  const predKeys = new Map();
  for (const p of preds) predKeys.set(key(p), p);
  let tp = 0;
  const fn = [];
  for (const label of labels) {
    if (predKeys.has(key(label))) {
      tp += 1;
      predKeys.delete(key(label));
    } else {
      fn.push(label);
    }
  }
  const fp = [...predKeys.values()];
  return { tp, fp, fn, labels: labels.length };
}

const byCategory = new Map();
const totals = { tp: 0, fp: 0, fn: 0, docs: 0, positives: 0, negatives: 0 };
for (const doc of corpus.documents) {
  const m = measure(doc);
  const cat = byCategory.get(doc.category) || { tp: 0, fp: 0, fn: 0, docs: 0, positives: 0, negatives: 0 };
  cat.tp += m.tp;
  cat.fp += m.fp.length;
  cat.fn += m.fn.length;
  cat.docs += 1;
  cat.positives += doc.labels.length > 0 ? 1 : 0;
  cat.negatives += doc.labels.length > 0 ? 0 : 1;
  byCategory.set(doc.category, cat);
  totals.tp += m.tp;
  totals.fp += m.fp.length;
  totals.fn += m.fn.length;
  totals.docs += 1;
  totals.positives += doc.labels.length > 0 ? 1 : 0;
  totals.negatives += doc.labels.length > 0 ? 0 : 1;
}

const pct = (n, d) => (d ? (n / d * 100).toFixed(2) + '%' : 'n/a');
console.log('credit_card accuracy over', corpus.documents.length, 'synthetic documents');
console.log('');
console.log('category              docs  TP  FP  FN  precision  recall  FP-rate  FN-rate');
for (const [cat, m] of [...byCategory.entries()].sort()) {
  console.log(
    cat.padEnd(21),
    String(m.docs).padStart(4),
    String(m.tp).padStart(3),
    String(m.fp).padStart(3),
    String(m.fn).padStart(3),
    pct(m.tp, m.tp + m.fp).padStart(9),
    pct(m.tp, m.tp + m.fn).padStart(7),
    pct(m.fp, m.tp + m.fp).padStart(8),
    pct(m.fn, m.tp + m.fn).padStart(8),
  );
}
console.log('-'.repeat(86));
console.log(
  'TOTAL'.padEnd(21),
  String(totals.docs).padStart(4),
  String(totals.tp).padStart(3),
  String(totals.fp).padStart(3),
  String(totals.fn).padStart(3),
  pct(totals.tp, totals.tp + totals.fp).padStart(9),
  pct(totals.tp, totals.tp + totals.fn).padStart(7),
  pct(totals.fp, totals.tp + totals.fp).padStart(8),
  pct(totals.fn, totals.tp + totals.fn).padStart(8),
);

// Statistical false-positive exposure: uniformly random 4-digit groups
// (the shape of account-table rows), seeded so every run reproduces.
let seed = 20261222;
const rnd = () => {
  seed = (seed * 1103515245 + 12345) % 2147483648;
  return seed / 2147483648;
};
const group = () => String(Math.floor(rnd() * 10000)).padStart(4, '0');
const SAMPLES = 3000;
for (const n of [5, 6, 10, 20]) {
  let hits = 0;
  for (let i = 0; i < SAMPLES; i++) {
    const run = Array.from({ length: n }, group).join(' ');
    if (SR.detect(run).some((m) => m.class === CLASS)) hits += 1;
  }
  console.log(`random ${String(n).padStart(2)}-group runs flagged as credit_card: ${hits}/${SAMPLES} = ${(hits / SAMPLES * 100).toFixed(2)}% (seed 20261222, synthetic)`);
}

if (totals.fn > 0) {
  console.error('FALSE NEGATIVES present:', totals.fn);
  process.exitCode = 1;
}
if (totals.fp > 0) {
  console.error('FALSE POSITIVES present:', totals.fp);
  process.exitCode = 1;
}
