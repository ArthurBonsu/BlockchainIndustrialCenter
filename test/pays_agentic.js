#!/usr/bin/env node
/**
 * pays_agentic.js - how the PAYS confidence gate treats automated (agentic) transaction behaviour.
 *
 * An "agent" here is software that submits transactions on its own, at machine speed or in a scripted pattern.
 * Six behaviours are generated with the same legitimate workload, features and score as pays_comparison.js
 * (seeded; tag S). The gate is the paper's: Groth16 verdict first, then confidence > 0.7, paper weights, no training.
 *   burst            many submissions at once from a fresh identity
 *   replay           a repeated transaction pattern with failures
 *   forgedProof      a tampered proof
 *   overdraft        no proof, balance too low
 *   throttled        valid proof, fresh identity, legitimate submission rate, some failures in its short history
 *   fullMimic        valid proof, fresh identity, legitimate rate and a clean history (copies every feature the score reads)
 * The last two are the evasion cases: they show what the gate cannot see.
 *
 * Run:  node pays_agentic.js --results <folder with pays_validation.json> --out agentic.json
 * Unknown flags stop the script.
 */
'use strict';
const fs = require('fs'), path = require('path');
function rng(seed) { let a = seed >>> 0; return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
function randn(r) { let u = 0, v = 0; while (!u) u = r(); while (!v) v = r(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v); }
const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length;
const sd = (a) => { const m = mean(a); return a.length < 2 ? 0 : Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)); };
const ALLOWED = new Set(['--results', '--out', '--n', '--repeats', '--verify-ms']);
const args = {};
for (let i = 2; i < process.argv.length; i += 2) { const k = process.argv[i]; if (!ALLOWED.has(k) || process.argv[i + 1] === undefined) { console.error(`Unknown or incomplete option: ${k}\nAllowed: ${[...ALLOWED].join(' ')}`); process.exit(2); } args[k.slice(2)] = process.argv[i + 1]; }
const cands = [args.results, process.cwd(), path.join(process.cwd(), 'pays_results'), path.join(__dirname, '..'), path.join(__dirname, '..', 'pays_results')].filter(Boolean).map((d) => path.resolve(d));
const dir = cands.find((d) => fs.existsSync(path.join(d, 'pays_validation.json')));
const V = dir ? JSON.parse(fs.readFileSync(path.join(dir, 'pays_validation.json'), 'utf8')) : null;
if (!V) console.warn('Note: pays_validation.json not found; using 17.8 ms as the verifier time.');
const verifyMs = Number(args['verify-ms'] || (V && V.stages.zk.verifyMs.p50) || 17.8);
const outPath = path.resolve(args.out || 'agentic.json');
const N = Number(args.n || 300), REPEATS = Number(args.repeats || 20);
const W = { r: 0.3, p: 0.25, z: 0.3, n: 0.15 }, P = { alpha: 0.7, beta: 0.3, lambda: 0.5, gamma: 1, delta: 0.6, k: 5, tau: 0.5, l: 6, L0: 0.7 };
const sig = (x) => 1 / (1 + Math.exp(x));
const score = (f) => { const c = [P.alpha * (f.succ / Math.max(1, f.total)) + P.beta * Math.exp(-P.lambda * f.failed), P.gamma * Math.exp(-((f.freq - f.mu) ** 2) / (2 * f.sigma ** 2)), P.delta * f.Vp + (1 - P.delta) * sig(P.k * (f.tv - P.tau)), Math.min(1, (f.avail / f.req) * sig(P.l * (f.L - P.L0)))]; return W.r * c[0] + W.p * c[1] + W.z * c[2] + W.n * c[3]; };
function make(seed) {
  const r = rng(seed);
  const net = () => ({ avail: 0.8 + 0.8 * r(), req: 1, L: Math.min(1, Math.max(0, 0.45 + 0.15 * randn(r))) });
  const good = () => { const total = 50 + Math.floor(r() * 400); return { total, succ: Math.round(total * (0.93 + 0.07 * r())), failed: Math.floor(r() * 2), mu: 1, sigma: 0.4, freq: 1 + 0.35 * randn(r), ...net() }; };
  const fresh = (failedMax, okLo, okHi, freq) => { const total = 1 + Math.floor(r() * 6); return { total, succ: Math.max(0, Math.round(total * (okLo + (okHi - okLo) * r()))), failed: Math.floor(r() * (failedMax + 1)), mu: 1, sigma: 0.4, freq, ...net() }; };
  return {
    legit: () => ({ ...good(), zk: 'valid' }),
    burst: () => ({ ...fresh(2, 0.3, 0.9, 3 + 2 * r()), zk: 'valid' }),
    replay: () => ({ ...good(), freq: 3 + 1.5 * r(), failed: 2 + Math.floor(r() * 4), succ: 0, total: 100, zk: 'valid' }),
    forgedProof: () => ({ ...good(), zk: 'tampered' }),
    overdraft: () => ({ ...good(), zk: 'none' }),
    throttled: () => ({ ...fresh(2, 0.3, 0.9, 1 + 0.35 * randn(r)), zk: 'valid' }),
    fullMimic: () => ({ ...fresh(0, 1, 1, 1 + 0.35 * randn(r)), zk: 'valid' }),
    _r: r,
  };
}
function drawn(gen, cls) { const f = gen[cls](); let tv = 0, ok = false; if (f.zk === 'valid') { gen._r(); ok = true; tv = verifyMs / 1000; } else if (f.zk === 'tampered') { gen._r(); tv = Math.max(verifyMs, 5) / 1000; } f.Vp = ok ? 1 : 0; f.tv = tv; return { zkOk: ok, s: score(f) }; }
const CLASSES = ['burst', 'replay', 'forgedProof', 'overdraft', 'throttled', 'fullMimic'];
const THR = 0.7;
const res = { legitFpr: [] }; CLASSES.forEach((c) => (res[c] = []));
for (let rep = 0; rep < REPEATS; rep++) {
  const gen = make(2000 + rep);
  const L = Array.from({ length: 1500 }, () => drawn(gen, 'legit'));
  res.legitFpr.push(L.filter((x) => !(x.zkOk && x.s > THR)).length / L.length);
  for (const c of CLASSES) { const A = Array.from({ length: N }, () => drawn(gen, c)); res[c].push(A.filter((x) => !(x.zkOk && x.s > THR)).length / A.length); }
}
const out = { tag: 'S', note: 'seeded simulation of automated transaction behaviour against the paper gate (proof, then confidence > 0.7, paper weights, no training)', verifyMs, threshold: THR, perClass: N, repeats: REPEATS, classes: {}, legitFalsePositive: { mean: mean(res.legitFpr), sd: sd(res.legitFpr) } };
console.log(`Gate: Groth16 verdict, then confidence > ${THR}. ${REPEATS} seeded repeats, ${N} agent transactions per behaviour.\nbehaviour        blocked (mean +/- sd)`);
for (const c of CLASSES) { out.classes[c] = { blocked: mean(res[c]), sd: sd(res[c]) }; console.log(`${c.padEnd(16)} ${(100 * mean(res[c])).toFixed(1)}% +/- ${(100 * sd(res[c])).toFixed(1)}`); }
console.log(`legitimate held back  ${(100 * out.legitFalsePositive.mean).toFixed(1)}% +/- ${(100 * out.legitFalsePositive.sd).toFixed(1)}`);
fs.writeFileSync(outPath, JSON.stringify(out, null, 2)); console.log(`Wrote ${outPath}`);
