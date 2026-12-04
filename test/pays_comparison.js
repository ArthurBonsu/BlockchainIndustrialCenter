#!/usr/bin/env node
/**
 * pays_comparison.js - compare the PAYS confidence score with trained baselines on the same workload.
 *
 * What it does
 *   1. Regenerates the seeded 1,800-transaction workload of the confidence stage of passchain_validation.js
 *      (1,500 legitimate + 5 fault classes x 60). Same generator, same seed (77), same split seed (123).
 *      The zk verdict of each transaction follows its class (valid proof -> accepted, tampered -> rejected,
 *      no proof -> rejected) and the verification time is the measured median of the Groth16 verifier
 *      stored in pays_validation.json (stages.zk.verifyMs.p50). This script does not run the prover.
 *   2. Checks the regenerated workload against the numbers stored in pays_validation.json
 *      (stages.conf.formula.gates). The check is printed; small differences come from the verifier timing.
 *   3. Scores the workload with PAYS (paper weights, no training; fitted weights) and with three
 *      baselines that learn from the same labelled calibration rows: logistic regression, a one-hidden-layer
 *      neural network and a z-score anomaly detector fitted on legitimate history only.
 *   4. Repeats the comparison over 30 random 30/70 splits and over several label budgets.
 *   5. Prints the reported figures of the related works from reported_baselines.json next to the result,
 *      labelled as literature (L): they come from other datasets and are not re-run here.
 *
 * Run (needs Node 16 or later, nothing to install):
 *   node pays_comparison.js --results ../ --out comparison.json
 *   --results  folder holding pays_validation.json (default: the folder above this script)
 *   --baselines  path of reported_baselines.json (default: next to this script)
 *   --out      output JSON (default: comparison.json in the current folder)
 *   --verify-ms  override the verifier time in milliseconds (default: the measured median)
 *   --repeats  number of random splits (default 30)
 * Unknown flags stop the script, so a typing slip cannot overwrite a result file.
 */
'use strict';
const fs = require('fs');
const path = require('path');

// ---------------------------------------------------------------- helpers (same definitions as passchain_validation.js)
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function randn(r) {
  let u = 0,
    v = 0;
  while (!u) u = r();
  while (!v) v = r();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}
const sum = (a) => a.reduce((x, y) => x + y, 0);
const mean = (a) => sum(a) / a.length;
const sd = (a) => {
  if (a.length < 2) return 0;
  const m = mean(a);
  return Math.sqrt(sum(a.map((x) => (x - m) ** 2)) / (a.length - 1));
};
function pct(a, p) {
  const s = [...a].sort((x, y) => x - y);
  const i = (s.length - 1) * p,
    lo = Math.floor(i),
    hi = Math.ceil(i);
  return s[lo] + (s[hi] - s[lo]) * (i - lo);
}
const aucOf = (pos, neg) => {
  let c = 0;
  for (const p of pos) for (const n of neg) c += p > n ? 1 : p === n ? 0.5 : 0;
  return c / (pos.length * neg.length);
};

// ---------------------------------------------------------------- arguments
const ALLOWED = new Set(['--results', '--baselines', '--out', '--verify-ms', '--repeats']);
const args = {};
for (let i = 2; i < process.argv.length; i += 2) {
  const k = process.argv[i];
  if (!ALLOWED.has(k) || process.argv[i + 1] === undefined) {
    console.error(`Unknown or incomplete option: ${k}\nAllowed: ${[...ALLOWED].join(' ')}`);
    process.exit(2);
  }
  args[k.slice(2)] = process.argv[i + 1];
}
const here = __dirname;
const resultsDir = path.resolve(args.results || path.join(here, '..'));
const baselinesPath = path.resolve(args.baselines || path.join(here, 'reported_baselines.json'));
const outPath = path.resolve(args.out || 'comparison.json');
const REPEATS = Number(args.repeats || 30);

let stored = null;
try {
  stored = JSON.parse(fs.readFileSync(path.join(resultsDir, 'pays_validation.json'), 'utf8'));
} catch (e) {
  console.warn(`Note: pays_validation.json not found in ${resultsDir}; the reproduction check is skipped.`);
}
const verifyMs = Number(args['verify-ms'] || (stored && stored.stages.zk.verifyMs.p50) || 17.8);

// ---------------------------------------------------------------- 1. workload
const W = { r: 0.3, p: 0.25, z: 0.3, n: 0.15 };
const P = { alpha: 0.7, beta: 0.3, lambda: 0.5, gamma: 1, delta: 0.6, k: 5, tau: 0.5, l: 6, L0: 0.7 };
const sig = (x) => 1 / (1 + Math.exp(x)); // same (decreasing) form as the validation script
const comps = (f) => [
  P.alpha * (f.succ / Math.max(1, f.total)) + P.beta * Math.exp(-P.lambda * f.failed),
  P.gamma * Math.exp(-((f.freq - f.mu) ** 2) / (2 * f.sigma ** 2)),
  P.delta * f.Vp + (1 - P.delta) * sig(P.k * (f.tv - P.tau)),
  Math.min(1, (f.avail / f.req) * sig(P.l * (f.L - P.L0))),
];
const paperScore = (c) => W.r * c[0] + W.p * c[1] + W.z * c[2] + W.n * c[3];

function workload(seed, nLegit, nAttack) {
  const r = rng(seed);
  const net = () => ({ avail: 0.8 + 0.8 * r(), req: 1, L: Math.min(1, Math.max(0, 0.45 + 0.15 * randn(r))) });
  const good = () => {
    const total = 50 + Math.floor(r() * 400);
    return { total, succ: Math.round(total * (0.93 + 0.07 * r())), failed: Math.floor(r() * 2), mu: 1, sigma: 0.4, freq: 1 + 0.35 * randn(r), ...net() };
  };
  const gen = {
    legit: () => ({ ...good(), zk: 'valid' }),
    invalidProof: () => ({ ...good(), zk: 'tampered' }),
    insufficientBalance: () => ({ ...good(), zk: 'none' }),
    sybilBurst: () => ({ total: 1 + Math.floor(r() * 6), succ: 1 + Math.floor(r() * 3), failed: Math.floor(r() * 3), mu: 1, sigma: 0.4, freq: 3 + 2 * r(), ...net(), zk: 'valid' }),
    replayPattern: () => ({ ...good(), freq: 3 + 1.5 * r(), failed: 2 + Math.floor(r() * 4), succ: 0, total: 100, zk: 'valid' }),
    lowRepValidProof: () => {
      const total = 80 + Math.floor(r() * 100);
      return { total, succ: Math.round(total * (0.35 + 0.3 * r())), failed: 3 + Math.floor(r() * 5), mu: 1, sigma: 0.4, freq: 1 + 0.4 * randn(r), ...net(), zk: 'valid' };
    },
  };
  const mix = { legit: nLegit };
  for (const k of Object.keys(gen)) if (k !== 'legit') mix[k] = Math.round(nAttack / 5);
  const rows = [];
  for (const [cls, n] of Object.entries(mix))
    for (let i = 0; i < n; i++) {
      const f = gen[cls]();
      let ok = false,
        tv = 0;
      if (f.zk === 'valid') {
        r(); // the validation script draws a proof from its pool here
        ok = true;
        tv = verifyMs / 1000;
      } else if (f.zk === 'tampered') {
        r();
        ok = false;
        tv = Math.max(verifyMs, 5) / 1000;
      }
      f.Vp = ok ? 1 : 0;
      f.tv = tv;
      const c = comps(f);
      rows.push({
        cls,
        bad: cls !== 'legit',
        zkOk: ok,
        s: paperScore(c),
        c,
        rep: (P.alpha * f.succ) / Math.max(1, f.total),
        // raw features for the learned baselines
        raw: [f.succ / Math.max(1, f.total), f.failed, Math.abs(f.freq - f.mu) / f.sigma, ok ? 1 : 0, f.avail / f.req, f.L],
      });
    }
  return { rows, mix };
}

// ---------------------------------------------------------------- 2. scorers (all return "goodness": higher = more trustworthy)
function fitWeights(rows) {
  const goodCount = rows.filter((x) => !x.bad).length,
    badCount = rows.length - goodCount;
  let w = [1, 1, 1, 1],
    bias = -2;
  for (let it = 0; it < 3000; it++) {
    const gw = [0, 0, 0, 0];
    let gb = 0;
    for (const x of rows) {
      const z = bias + w[0] * x.c[0] + w[1] * x.c[1] + w[2] * x.c[2] + w[3] * x.c[3];
      const err = (0.5 / (x.bad ? badCount : goodCount)) * (1 / (1 + Math.exp(-z)) - (x.bad ? 0 : 1));
      for (let i = 0; i < 4; i++) gw[i] += err * x.c[i];
      gb += err;
    }
    for (let i = 0; i < 4; i++) w[i] = Math.max(0, w[i] - 2 * (gw[i] + 1e-3 * w[i]));
    bias -= 2 * gb;
  }
  const t = sum(w) || 1;
  return w.map((v) => v / t);
}
function standardiser(rows) {
  const d = rows[0].raw.length,
    m = [],
    s = [];
  for (let j = 0; j < d; j++) {
    const col = rows.map((x) => x.raw[j]);
    m.push(mean(col));
    s.push(sd(col) || 1);
  }
  return (x) => x.raw.map((v, j) => (v - m[j]) / s[j]);
}
function fitLogistic(rows) {
  const z = standardiser(rows),
    d = rows[0].raw.length,
    nG = rows.filter((x) => !x.bad).length,
    nB = rows.length - nG;
  let w = new Array(d).fill(0),
    b = 0;
  const Z = rows.map(z);
  for (let it = 0; it < 2000; it++) {
    const gw = new Array(d).fill(0);
    let gb = 0;
    rows.forEach((x, i) => {
      const p = 1 / (1 + Math.exp(-(b + Z[i].reduce((s, v, j) => s + v * w[j], 0))));
      const e = (0.5 / (x.bad ? nB : nG)) * (p - (x.bad ? 0 : 1));
      for (let j = 0; j < d; j++) gw[j] += e * Z[i][j];
      gb += e;
    });
    for (let j = 0; j < d; j++) w[j] -= 2 * (gw[j] + 1e-3 * w[j]);
    b -= 2 * gb;
  }
  return (x) => b + z(x).reduce((s, v, j) => s + v * w[j], 0);
}
function fitMLP(rows, seed) {
  const z = standardiser(rows),
    d = rows[0].raw.length,
    H = 8,
    r = rng(seed),
    nG = rows.filter((x) => !x.bad).length,
    nB = rows.length - nG;
  const W1 = Array.from({ length: H }, () => Array.from({ length: d }, () => 0.5 * randn(r)));
  const b1 = new Array(H).fill(0),
    W2 = Array.from({ length: H }, () => 0.5 * randn(r));
  let b2 = 0;
  const Z = rows.map(z);
  const fwd = (zz) => {
    const h = W1.map((row, k) => Math.tanh(b1[k] + row.reduce((s, v, j) => s + v * zz[j], 0)));
    return { h, o: b2 + h.reduce((s, v, k) => s + v * W2[k], 0) };
  };
  for (let ep = 0; ep < 1200; ep++) {
    const gW1 = W1.map((row) => row.map(() => 0)),
      gb1 = new Array(H).fill(0),
      gW2 = new Array(H).fill(0);
    let gb2 = 0;
    rows.forEach((x, i) => {
      const { h, o } = fwd(Z[i]);
      const e = (0.5 / (x.bad ? nB : nG)) * (1 / (1 + Math.exp(-o)) - (x.bad ? 0 : 1));
      gb2 += e;
      for (let k = 0; k < H; k++) {
        gW2[k] += e * h[k];
        const dh = e * W2[k] * (1 - h[k] * h[k]);
        gb1[k] += dh;
        for (let j = 0; j < d; j++) gW1[k][j] += dh * Z[i][j];
      }
    });
    const lr = 1.5;
    b2 -= lr * gb2;
    for (let k = 0; k < H; k++) {
      W2[k] -= lr * (gW2[k] + 1e-3 * W2[k]);
      b1[k] -= lr * gb1[k];
      for (let j = 0; j < d; j++) W1[k][j] -= lr * (gW1[k][j] + 1e-3 * W1[k][j]);
    }
  }
  return (x) => fwd(z(x)).o;
}
function fitZ(rows) {
  const legit = rows.filter((x) => !x.bad),
    d = legit[0].raw.length,
    m = [],
    s = [];
  for (let j = 0; j < d; j++) {
    const col = legit.map((x) => x.raw[j]);
    m.push(mean(col));
    s.push(sd(col) || 1);
  }
  return (x) => -Math.sqrt(sum(x.raw.map((v, j) => ((v - m[j]) / s[j]) ** 2)));
}

// ---------------------------------------------------------------- 3. evaluation
function evaluate(test, score, thr, zkGate) {
  const decideGood = (x) => (zkGate ? x.zkOk : true) && score(x) > thr;
  const L = test.filter((x) => !x.bad),
    B = test.filter((x) => x.bad);
  const tp = B.filter((x) => !decideGood(x)).length,
    fp = L.filter((x) => !decideGood(x)).length;
  const prec = tp / Math.max(1, tp + fp),
    rc = tp / B.length;
  const sc = (x) => (zkGate && !x.zkOk ? -1e9 : score(x));
  return { tpr: rc, fpr: fp / L.length, f1: (2 * prec * rc) / Math.max(1e-9, prec + rc), auc: aucOf(L.map(sc), B.map(sc)) };
}
const thr1 = (calib, score) => pct(calib.filter((x) => !x.bad).map(score), 0.01);

const METHODS = [
  { id: 'paper', name: 'PAYS score, paper weights', needsLabels: false },
  { id: 'paperZk', name: 'PAYS: ZK gate, then paper weights', needsLabels: false },
  { id: 'fitted', name: 'PAYS score, fitted weights', needsLabels: true },
  { id: 'fittedZk', name: 'PAYS: ZK gate, then fitted weights', needsLabels: true },
  { id: 'lr', name: 'Logistic regression on raw features', needsLabels: true },
  { id: 'mlp', name: 'Neural network (8 hidden units) on raw features', needsLabels: true },
  { id: 'zscore', name: 'Z-score anomaly detector (legitimate history only)', needsLabels: false, needsLegitHistory: true },
];
function runAll(calib, test, seed) {
  const out = {};
  const sPaper = (x) => x.s;
  out.paper = evaluate(test, sPaper, thr1(calib, sPaper), false);
  out.paperZk = evaluate(test, sPaper, thr1(calib, sPaper), true);
  const fw = fitWeights(calib),
    sFit = (x) => fw[0] * x.c[0] + fw[1] * x.c[1] + fw[2] * x.c[2] + fw[3] * x.c[3];
  out.fitted = evaluate(test, sFit, thr1(calib, sFit), false);
  out.fittedZk = evaluate(test, sFit, thr1(calib, sFit), true);
  out.fittedWeights = fw;
  const lr = fitLogistic(calib);
  out.lr = evaluate(test, lr, thr1(calib, lr), false);
  const mlp = fitMLP(calib, seed);
  out.mlp = evaluate(test, mlp, thr1(calib, mlp), false);
  const zs = fitZ(calib);
  out.zscore = evaluate(test, zs, thr1(calib, zs), false);
  return out;
}
const summarise = (xs) => ({ mean: mean(xs), sd: sd(xs), min: Math.min(...xs), max: Math.max(...xs), n: xs.length });
const f1 = (v, d = 1) => (v * 100).toFixed(d);

// ---------------------------------------------------------------- 4. run
const nLegit = stored ? stored.stages.conf.formula.counts.legit : 1500;
const nAttack = stored ? Object.values(stored.stages.conf.formula.counts).slice(1).reduce((a, b) => a + b, 0) : 300;
const { rows, mix } = workload(77, nLegit, nAttack);
console.log(`Workload: ${rows.length} transactions (${JSON.stringify(mix)}); verifier time ${verifyMs.toFixed(2)} ms\n`);

// 4a. the paper's own split (seed 123): reproduction check with the paper's fixed threshold rule
const rs = rng(123),
  calib0 = [],
  test0 = [];
rows.forEach((x) => (rs() < 0.3 ? calib0 : test0).push(x));
const check = {};
{
  // Gates of the validation script: no training, fixed gates.
  const gate = (decide, sc) => {
    const L = test0.filter((x) => !x.bad),
      B = test0.filter((x) => x.bad);
    const tp = B.filter((x) => !decide(x)).length,
      fp = L.filter((x) => !decide(x)).length;
    const prec = tp / Math.max(1, tp + fp),
      rc = tp / B.length;
    return { tpr: rc, fpr: fp / L.length, f1: (2 * prec * rc) / Math.max(1e-9, prec + rc), auc: sc ? aucOf(L.map(sc), B.map(sc)) : null };
  };
  // threshold search as in the validation script
  let THR = 0.5,
    bt = -1;
  for (let t = 0.3; t <= 0.95; t += 0.01) {
    const L = calib0.filter((x) => !x.bad),
      B = calib0.filter((x) => x.bad);
    const fpr = L.filter((x) => !(x.s > t)).length / L.length,
      tpr = B.filter((x) => !(x.s > t)).length / B.length;
    if (fpr <= 0.01 && tpr > bt) {
      bt = tpr;
      THR = +t.toFixed(2);
    }
  }
  check.threshold = THR;
  check.zkOnly = gate((x) => x.zkOk, (x) => (x.zkOk ? 1 : 0));
  check.reputationOnly = gate((x) => x.rep >= 0.5, (x) => x.rep);
  check.confidence = gate((x) => x.s > THR, (x) => x.s);
  check.confidencePlusZkGate = gate((x) => x.zkOk && x.s > THR, (x) => (x.zkOk ? x.s : -1));
}
console.log('Reproduction check against pays_validation.json (stages.conf.formula.gates), paper split');
console.log('gate                       regenerated TPR/FPR/AUC      stored TPR/FPR/AUC');
const repro = {};
for (const [k, label] of [['zkOnly', 'ZK only'], ['reputationOnly', 'reputation only'], ['confidence', 'confidence'], ['confidencePlusZkGate', 'ZK gate + confidence']]) {
  const g = check[k],
    s = stored && stored.stages.conf.formula.gates[k];
  repro[k] = { regenerated: g, stored: s ? { tpr: s.tpr, fpr: s.fpr, auc: s.auc } : null };
  console.log(`${label.padEnd(26)} ${f1(g.tpr)}% / ${f1(g.fpr)}% / ${g.auc.toFixed(3)}      ${s ? `${f1(s.tpr)}% / ${f1(s.fpr)}% / ${s.auc.toFixed(3)}` : 'n/a'}`);
}
console.log(`threshold ${check.threshold} (stored: ${stored ? stored.stages.conf.formula.threshold : 'n/a'})\n`);

// 4b. 30 random 30/70 splits, same 1% rule for every method that needs a threshold
const per = Object.fromEntries(METHODS.map((m) => [m.id, { tpr: [], fpr: [], f1: [], auc: [] }]));
const weightsSeen = [];
for (let rep = 0; rep < REPEATS; rep++) {
  const r2 = rng(5000 + rep),
    c = [],
    t = [];
  rows.forEach((x) => (r2() < 0.3 ? c : t).push(x));
  const res = runAll(c, t, 900 + rep);
  weightsSeen.push(res.fittedWeights);
  for (const m of METHODS) for (const k of ['tpr', 'fpr', 'f1', 'auc']) per[m.id][k].push(res[m.id][k]);
}
const splitSummary = Object.fromEntries(METHODS.map((m) => [m.id, Object.fromEntries(['tpr', 'fpr', 'f1', 'auc'].map((k) => [k, summarise(per[m.id][k])]))]));
console.log(`Same-workload comparison, ${REPEATS} random 30/70 splits (mean +/- sd), threshold = 1% of legitimate calibration rows`);
console.log('method'.padEnd(54) + 'labels  TPR%          FPR%         F1           AUC');
for (const m of METHODS) {
  const s = splitSummary[m.id];
  console.log(
    `${m.name.padEnd(54)}${(m.needsLabels ? 'yes' : m.needsLegitHistory ? 'legit' : 'no').padEnd(8)}${f1(s.tpr.mean)}+/-${f1(s.tpr.sd)}  ${f1(s.fpr.mean)}+/-${f1(s.fpr.sd)}  ${s.f1.mean.toFixed(3)}+/-${s.f1.sd.toFixed(3)}  ${s.auc.mean.toFixed(3)}+/-${s.auc.sd.toFixed(3)}`,
  );
}

// 4c. label budget: how many labelled calibration rows each method gets (PAYS paper weights needs none, fixed threshold 0.7)
const budgets = [0.02, 0.05, 0.1, 0.3];
const budget = {};
console.log('\nLabel budget (TPR% at the stated FPR%, mean of 20 splits). PAYS paper weights use the fixed threshold 0.7 and no labels.');
{
  const fixed = [];
  for (let rep = 0; rep < 20; rep++) {
    const r2 = rng(7000 + rep),
      t = [];
    rows.forEach((x) => (r2() < 0.7 ? t.push(x) : 0));
    fixed.push(evaluate(t, (x) => x.s, 0.7, true));
  }
  budget.paperFixed = { tpr: mean(fixed.map((x) => x.tpr)), fpr: mean(fixed.map((x) => x.fpr)), f1: mean(fixed.map((x) => x.f1)), auc: mean(fixed.map((x) => x.auc)) };
  console.log(`PAYS paper weights, ZK gate, threshold 0.7, no labels: TPR ${f1(budget.paperFixed.tpr)} / FPR ${f1(budget.paperFixed.fpr)} / F1 ${budget.paperFixed.f1.toFixed(3)}`);
}
for (const frac of budgets) {
  const acc = { fittedZk: [], lr: [], mlp: [] },
    accF = { fittedZk: [], lr: [], mlp: [] },
    nLab = [];
  for (let rep = 0; rep < 20; rep++) {
    const r2 = rng(9000 + rep),
      c = [],
      t = [];
    rows.forEach((x) => (r2() < 0.7 ? t.push(x) : r2() < frac / 0.3 ? c.push(x) : 0));
    // keep a floor of a few rows of each kind so that a fit is possible
    if (c.filter((x) => x.bad).length < 3 || c.filter((x) => !x.bad).length < 10) continue;
    nLab.push(c.length);
    const res = runAll(c, t, 300 + rep);
    for (const k of Object.keys(acc)) {
      acc[k].push(res[k].tpr);
      accF[k].push(res[k].fpr);
    }
  }
  budget[frac] = { labelledRows: mean(nLab), usable: nLab.length };
  for (const k of Object.keys(acc)) budget[frac][k] = { tpr: mean(acc[k]), fpr: mean(accF[k]) };
  console.log(
    `${String(Math.round(mean(nLab))).padStart(4)} labelled rows (${f1(frac, 0)}% of the data): fitted+ZK ${f1(budget[frac].fittedZk.tpr)} / ${f1(budget[frac].fittedZk.fpr)}   LR ${f1(budget[frac].lr.tpr)} / ${f1(budget[frac].lr.fpr)}   NN ${f1(budget[frac].mlp.tpr)} / ${f1(budget[frac].mlp.fpr)}`,
  );
}

// 4d. reported figures of the related works (literature, not re-run)
let reported = null;
try {
  reported = JSON.parse(fs.readFileSync(baselinesPath, 'utf8'));
  console.log('\nReported in the literature (tag L, other datasets, not re-run here):');
  for (const w of reported.works) console.log(` - ${w.short} (${w.venue}): ${w.reported.map((q) => `${q.metric} ${q.value}`).join('; ') || 'no figure read'} | ${w.dataset}`);
} catch (e) {
  console.warn(`Note: ${baselinesPath} not found; the literature rows are skipped.`);
}

const result = {
  tag: 'S+M',
  note: 'workload regenerated with the generator and seeds of passchain_validation.js stage conf; zk verdict by class, verifier time from stages.zk.verifyMs.p50; not a re-run of the prover',
  generated: new Date().toISOString(),
  verifyMs,
  counts: mix,
  reproduction: repro,
  threshold: check.threshold,
  splits: REPEATS,
  methods: METHODS,
  perSplit: splitSummary,
  fittedWeightsMean: [0, 1, 2, 3].map((i) => mean(weightsSeen.map((w) => w[i]))),
  labelBudget: budget,
  reported,
};
fs.writeFileSync(outPath, JSON.stringify(result, null, 2));
console.log(`\nWrote ${outPath}`);
