// Strebacom: blockless certified path, order-free checkpoints, evidence-driven modes.
use crate::{common::*, net::*};
use ed25519_dalek::{SigningKey, VerifyingKey};
use std::{
    collections::{BTreeMap, BTreeSet, HashMap, HashSet},
    sync::Arc,
    time::{Duration, Instant},
};
#[derive(Default)]
struct K {
    voted: Option<H32>,
    resv: i64,
    applied: Option<H32>,
    seen: Vec<(u16, H32, Arc<Vec<u8>>)>,
    prov: bool,
}
struct Prop {
    hs: Vec<H32>,
    es: Vec<H32>,
    raw: Vec<u8>,
    pos: usize,
    dig: Option<(Vec<u8>, Vec<u16>)>,
}
pub struct S {
    net: Net,
    sk: SigningKey,
    vpk: Vec<VerifyingKey>,
    apk: Vec<VerifyingKey>,
    n: usize,
    q: usize,
    f: usize,
    bal: Vec<i64>,
    pend: Vec<i64>,
    nseq: Vec<u32>,
    ks: HashMap<u64, K>,
    bodies: HashMap<H32, (Tx, usize)>,
    parked: HashMap<u32, BTreeMap<u32, Tx>>,
    out: Vec<u8>,
    last: Instant,
    fint: Duration,
    replies: HashMap<usize, Vec<u8>>,
    asked: HashMap<H32, Instant>,
    lt: Vec<u16>,
    un: HashSet<H32>,
    done: HashSet<H32>,
    ck: u64,
    ckt: Instant,
    cki: Duration,
    vto: Duration,
    props: BTreeMap<(u64, u64), Prop>,
    tried: Instant,
    cvoted: HashMap<u64, Vec<u8>>,
    cv: HashMap<u64, HashMap<Vec<u8>, BTreeMap<u16, Vec<u8>>>>,
    hist: Vec<(Vec<u8>, Vec<Vec<u8>>)>,
    lastreq: Instant,
    digs: Vec<String>,
    ev: BTreeMap<H32, (u8, i32, Vec<u8>)>,
    evdone: HashSet<H32>,
    modes: Vec<u8>,
    quiet: u32,
    hold: u32,
    culprits: BTreeSet<u16>,
    halted: bool,
    bench: bool,
    byz: String,
    forks: Vec<String>,
    cnt: BTreeMap<&'static str, u64>,
    reach: Vec<u64>,
}
fn lt_add(st: &mut [u16], h: &H32) {
    let mut b = [0u8; 2048];
    let mut x = blake3::Hasher::new();
    x.update(b"L");
    x.update(h);
    x.finalize_xof().fill(&mut b);
    for (l, c) in st.iter_mut().zip(b.chunks_exact(2)) {
        *l = l.wrapping_add(u16a(c));
    }
}
fn lt_dig(st: &[u16]) -> H32 {
    let v: Vec<u8> = st.iter().flat_map(|x| x.to_le_bytes()).collect();
    sha(&[b"D", &v])
}
/// Vote frame: voter u16 | count u32 | count * (key u64, hash 32) | sig 64. Signature covers the SHA-256 of all that precedes it.
fn frame_ok(p: &[u8], vpk: &[VerifyingKey]) -> bool {
    if p.len() < 70 {
        return false;
    }
    let c = u32a(&p[2..]) as usize;
    let v = u16a(p) as usize;
    v < vpk.len()
        && p.len() == 70 + 40 * c
        && verify(&vpk[v], &sha(&[b"F", &p[..6 + 40 * c]]), &p[6 + 40 * c..])
}
impl S {
    pub fn new(net: Net) -> S {
        let (id, n) = (net.id, net.n);
        let ac: usize = argn("accts", "1000");
        let f = (n - 1) / 3;
        let now = Instant::now();
        S {
            sk: key("val", id),
            vpk: (0..n).map(|i| key("val", i).verifying_key()).collect(),
            apk: (0..ac).map(|i| key("acct", i).verifying_key()).collect(),
            n,
            f,
            q: argn("q", &((n + f + 2) / 2).to_string()),
            bal: vec![argn("bal", "1000000"); ac],
            pend: vec![0; ac],
            nseq: vec![0; ac],
            ks: HashMap::new(),
            bodies: HashMap::new(),
            parked: HashMap::new(),
            out: vec![],
            last: now,
            fint: Duration::from_micros(argn("fint", "5000")),
            replies: HashMap::new(),
            asked: HashMap::new(),
            lt: vec![0; 1024],
            un: HashSet::new(),
            done: HashSet::new(),
            ck: 0,
            ckt: now,
            cki: Duration::from_millis(argn("ck", "250")),
            vto: Duration::from_millis(argn("vto", "1500")),
            props: BTreeMap::new(),
            tried: now,
            cvoted: HashMap::new(),
            cv: HashMap::new(),
            hist: vec![],
            lastreq: now,
            digs: vec![],
            ev: BTreeMap::new(),
            evdone: HashSet::new(),
            modes: vec![0, 0],
            quiet: 0,
            hold: argn("hold", "3"),
            culprits: BTreeSet::new(),
            halted: false,
            bench: arg("bench", "1") == "1",
            byz: String::new(),
            forks: vec![],
            cnt: BTreeMap::new(),
            reach: vec![0; 4],
            net,
        }
    }
    fn c(&mut self, k: &'static str) {
        *self.cnt.entry(k).or_default() += 1;
    }
    fn reply(&mut self, k: u64, h: &H32, tier: u8) {
        self.reach[tier as usize] += 1;
        let m = self.modes[self.ck as usize];
        if !self.bench && ((m >= 1 && tier == 1) || (m >= 2 && tier == 2)) {
            return;
        }
        if let Some((_, c)) = self.bodies.get(h) {
            if *c > 0 {
                let b = self.replies.entry(*c).or_default();
                b.extend(k.to_le_bytes());
                b.extend(&h[..8]);
                b.push(tier);
            }
        }
    }
    fn ask(&mut self, h: H32, to: Option<usize>) {
        let now = Instant::now();
        if self
            .asked
            .get(&h)
            .map_or(false, |t| now - *t < Duration::from_millis(400))
        {
            return;
        }
        self.asked.insert(h, now);
        let f = frame(FETCH, &h);
        match to {
            Some(j) if j != self.net.id => self.net.to(j, &f),
            _ => self.net.cast(&f),
        }
    }
    fn vote(&mut self, k: u64, h: &H32) {
        if (self.halted && self.byz != "equiv") || self.byz == "silent" {
            return;
        }
        self.out.extend(k.to_le_bytes());
        self.out.extend(h);
    }
    /// Accept a signature-checked transaction body.
    fn body(&mut self, t: Tx, conn: usize) {
        let (k, h) = (tx_key(&t), tx_hash(&t));
        let src = u32a(&t);
        if let Some(b) = self.bodies.get_mut(&h) {
            if conn > 0 {
                b.1 = conn;
            }
            let st = &self.ks[&k];
            let (v, a) = (st.voted == Some(h), st.applied == Some(h));
            if conn > 0 {
                self.c("resend");
                if a {
                    self.reply(k, &h, 2);
                    if self.done.contains(&h) {
                        self.reply(k, &h, 3);
                    }
                }
                if v {
                    self.vote(k, &h);
                }
            }
            return;
        }
        self.bodies.insert(h, (t, conn));
        let st = self.ks.entry(k).or_default();
        let other = st
            .voted
            .filter(|v| *v != h)
            .or(st.applied.filter(|v| *v != h));
        if let Some(o) = other {
            self.c("conflict");
            if let Some((ot, _)) = self.bodies.get(&o) {
                let mut e = ot.to_vec();
                e.extend(t);
                self.evidence(EVT, e);
            }
            if self.byz == "equiv" {
                self.vote(k, &h);
            }
        } else {
            self.parked
                .entry(src)
                .or_default()
                .entry(k as u32)
                .or_insert(t);
            self.unpark(src);
        }
        self.tally(k, h);
    }
    fn unpark(&mut self, a: u32) {
        loop {
            let s = self.nseq[a as usize];
            let Some(p) = self.parked.get_mut(&a) else {
                return;
            };
            while p.first_key_value().map_or(false, |(x, _)| *x < s) {
                p.pop_first();
            }
            let Some(t) = p.get(&s).copied() else {
                if p.is_empty() {
                    self.parked.remove(&a);
                }
                return;
            };
            let amt = u64a(&t[12..]);
            let av = self.bal[a as usize] - self.pend[a as usize];
            if amt == 0 || amt > i64::MAX as u64 || amt as i64 > av {
                self.cnt
                    .entry("held_balance")
                    .and_modify(|x| *x += 1)
                    .or_insert(1);
                return;
            }
            p.remove(&s);
            self.nseq[a as usize] = s + 1;
            self.pend[a as usize] += amt as i64;
            let k = tx_key(&t);
            let h = tx_hash(&t);
            let st = self.ks.entry(k).or_default();
            st.voted = Some(h);
            st.resv = amt as i64;
            self.vote(k, &h);
        }
    }
    /// A frame whose votes all match certificates already held changes nothing, so its signature need not be checked. Any conflicting entry forces the check.
    fn redundant(&self, p: &[u8]) -> bool {
        if p.len() < 70 || p.len() != 70 + 40 * u32a(&p[2..]) as usize {
            return false;
        }
        p[6..p.len() - 64].chunks_exact(40).all(|e| {
            self.ks
                .get(&u64a(e))
                .map_or(false, |s| s.applied == Some(h32(&e[8..])))
        })
    }
    fn on_frame(&mut self, p: Vec<u8>, own: bool) {
        if !own && self.redundant(&p) {
            return;
        }
        if !own && !frame_ok(&p, &self.vpk) {
            self.c("bad_frame");
            return;
        }
        let v = u16a(&p);
        let c = u32a(&p[2..]) as usize;
        let p = Arc::new(p);
        for i in 0..c {
            let e = &p[6 + 40 * i..46 + 40 * i];
            let (k, h) = (u64a(e), h32(&e[8..]));
            let st = self.ks.entry(k).or_default();
            match st.seen.iter().find(|x| x.0 == v) {
                Some(x) if x.1 == h => {
                    continue;
                }
                Some(x) => {
                    let mut b = (x.2.len() as u32).to_le_bytes().to_vec();
                    b.extend(k.to_le_bytes());
                    b.extend(x.2.iter());
                    b.extend(p.iter());
                    let sec = !st.seen.iter().any(|y| y.0 == v && y.1 == h);
                    if sec {
                        st.seen.push((v, h, p.clone()));
                    }
                    self.evidence(EVV, b);
                }
                None => st.seen.push((v, h, p.clone())),
            }
            let conf = self.ks[&k].voted.map_or(false, |x| x != h);
            if conf && !self.bodies.contains_key(&h) {
                self.ask(h, Some(v as usize));
            }
            self.tally(k, h);
        }
    }
    /// Tier transitions depend only on the number of distinct signed votes.
    fn tally(&mut self, k: u64, h: H32) {
        let (q, f) = (self.q, self.f);
        let st = self.ks.get_mut(&k).unwrap();
        if st.applied == Some(h) {
            return;
        }
        let c = st.seen.iter().filter(|x| x.1 == h).count();
        let hb = self.bodies.contains_key(&h);
        if c > f && !st.prov && hb {
            st.prov = true;
            self.reply(k, &h, 1);
        }
        if c < q {
            return;
        }
        if !hb {
            self.ask(h, None);
            return;
        }
        let st = self.ks.get_mut(&k).unwrap();
        if let Some(a) = st.applied {
            let s = |x: H32| -> BTreeSet<u16> {
                st.seen.iter().filter(|y| y.1 == x).map(|y| y.0).collect()
            };
            let w = format!("{}:{:?}", k, s(a).intersection(&s(h)).collect::<Vec<_>>());
            if !self.forks.contains(&w) {
                self.forks.push(w);
            }
            return;
        }
        st.applied = Some(h);
        let r = std::mem::take(&mut st.resv);
        let (t, _) = self.bodies[&h];
        let (s, d, amt) = (
            u32a(&t) as usize,
            u32a(&t[8..]) as usize,
            u64a(&t[12..]) as i64,
        );
        self.pend[s] -= r;
        self.bal[s] -= amt;
        self.bal[d] += amt;
        self.nseq[s] = self.nseq[s].max(k as u32 + 1);
        if !self.done.contains(&h) {
            self.un.insert(h);
        }
        self.reply(k, &h, 2);
        if self.done.contains(&h) {
            self.reply(k, &h, 3);
        }
        if self.parked.contains_key(&(d as u32)) {
            self.unpark(d as u32);
        }
        if self.parked.contains_key(&(s as u32)) {
            self.unpark(s as u32);
        }
    }
    fn evidence(&mut self, kind: u8, b: Vec<u8>) {
        let (id, lvl, who);
        if kind == EVT {
            if b.len() != 168 || b[..8] != b[84..92] || b[..20] == b[84..104] {
                self.c("bad_evidence");
                return;
            }
            id = sha(&[b"et", &b[..8]]);
            if self.ev.contains_key(&id) {
                return;
            }
            let a = u32a(&b) as usize;
            if a >= self.apk.len()
                || !verify(&self.apk[a], &tx_msg(&b), &b[20..84])
                || !verify(&self.apk[a], &tx_msg(&b[84..]), &b[104..])
            {
                self.c("bad_evidence");
                return;
            }
            lvl = 1;
            who = -1;
        } else {
            if b.len() < 152 {
                self.c("bad_evidence");
                return;
            }
            let l = u32a(&b) as usize;
            let k = u64a(&b[4..]);
            if b.len() < 12 + l + 70 || l < 70 {
                self.c("bad_evidence");
                return;
            }
            let (x, y) = (&b[12..12 + l], &b[12 + l..]);
            id = sha(&[b"ev", &x[..2]]);
            if self.ev.contains_key(&id) {
                return;
            }
            // Both votes may sit in one frame or in two, so the test is on the set of hashes signed for key k.
            let hs = |p: &[u8]| -> HashSet<H32> {
                p[6..p.len() - 64]
                    .chunks_exact(40)
                    .filter(|e| u64a(e) == k)
                    .map(|e| h32(&e[8..]))
                    .collect()
            };
            if x[..2] != y[..2]
                || !frame_ok(x, &self.vpk)
                || !frame_ok(y, &self.vpk)
                || hs(x).union(&hs(y)).count() < 2
            {
                self.c("bad_evidence");
                return;
            }
            lvl = 2;
            who = u16a(x) as i32;
            self.culprits.insert(who as u16);
            if self.culprits.len() > self.f {
                self.halted = true;
                self.out.clear();
            }
        }
        self.net.cast(&frame(kind, &b));
        self.ev.insert(id, (lvl, who, b));
        self.try_ck();
    }
    /// Proposal: k u64 | view u64 | nh u32 | ne u32 | hashes | evidence ids | leader signature.
    fn on_prop(&mut self, p: Vec<u8>) {
        if p.len() < 88 {
            self.c("bad_prop");
            return;
        }
        let (k, w) = (u64a(&p), u64a(&p[8..]));
        let (nh, ne) = (u32a(&p[16..]) as usize, u32a(&p[20..]) as usize);
        if p.len() != 88 + 32 * (nh + ne) {
            self.c("bad_prop");
            return;
        }
        if k < self.ck || k > self.ck + 64 || self.props.contains_key(&(k, w)) {
            return;
        }
        let e = p.len() - 64;
        let l = (k.wrapping_add(w) % self.n as u64) as usize;
        if !verify(&self.vpk[l], &sha(&[b"O", &p[..e]]), &p[e..]) {
            self.c("bad_prop");
            return;
        }
        let g = |i: usize| h32(&p[24 + 32 * i..]);
        let pr = Prop {
            hs: (0..nh).map(g).collect(),
            es: (nh..nh + ne).map(g).collect(),
            raw: p.clone(),
            pos: 0,
            dig: None,
        };
        self.props.insert((k, w), pr);
        self.try_ck();
    }
    /// Digest of the accumulator after this delta; None while a certificate or evidence item is still missing.
    fn ready(&mut self, kw: (u64, u64)) -> bool {
        let late = self.ckt.elapsed() > self.cki * 2;
        let mut ask = vec![];
        {
            let p = self.props.get_mut(&kw).unwrap();
            if p.dig.is_some() {
                return true;
            }
            let miss = |h: &H32| {
                !self
                    .bodies
                    .get(h)
                    .map_or(false, |(t, _)| self.ks[&tx_key(t)].applied == Some(*h))
            };
            while p.pos < p.hs.len() && !miss(&p.hs[p.pos]) {
                p.pos += 1;
            }
            if p.pos < p.hs.len() {
                if late {
                    ask = p.hs[p.pos..].iter().filter(|h| miss(h)).cloned().collect();
                }
            } else if p.es.iter().all(|e| self.ev.contains_key(e)) {
                let mut l = self.lt.clone();
                let mut s = HashSet::new();
                for h in &p.hs {
                    if self.done.contains(h) || !s.insert(h) {
                        return false;
                    }
                    lt_add(&mut l, h);
                }
                let mut es = p.es.clone();
                es.sort();
                let mut m = kw.0.to_le_bytes().to_vec();
                m.extend(lt_dig(&l));
                m.extend(sha(&[b"E", &es.concat()]));
                p.dig = Some((m, l));
                return true;
            }
        }
        for h in ask {
            self.ask(h, None);
        }
        false
    }
    fn try_ck(&mut self) {
        'o: loop {
            let k = self.ck;
            let vs: Vec<(u64, u64)> = self
                .props
                .range((k, 0)..=(k, u64::MAX))
                .map(|x| *x.0)
                .collect();
            for kw in vs {
                if !self.ready(kw) {
                    continue;
                }
                let m = self.props[&kw].dig.as_ref().unwrap().0.clone();
                if !self.cvoted.contains_key(&k) {
                    let mut m2 = m.clone();
                    if self.byz == "badacc" {
                        m2[9] ^= 1;
                    }
                    let mut v = (self.net.id as u16).to_le_bytes().to_vec();
                    v.extend(&m2);
                    v.extend(sign(&self.sk, &[b"C", &m2[..]].concat()));
                    self.cvoted.insert(k, v.clone());
                    self.net.cast(&frame(CKV, &v));
                    self.cv
                        .entry(k)
                        .or_default()
                        .entry(m2)
                        .or_default()
                        .insert(self.net.id as u16, v);
                }
                let Some(vs) = self.cv.get(&k).and_then(|x| x.get(&m)) else {
                    continue;
                };
                if vs.len() < self.q {
                    continue;
                }
                let vs: Vec<Vec<u8>> = vs.values().cloned().collect();
                let p = self.props.remove(&kw).unwrap();
                self.lt = p.dig.unwrap().1;
                self.ck += 1;
                self.ckt = Instant::now();
                self.digs
                    .push(m[8..16].iter().map(|b| format!("{:02x}", b)).collect());
                let mut lvl = 0;
                for e in &p.es {
                    self.evdone.insert(*e);
                    lvl = lvl.max(self.ev[e].0);
                }
                let bad: BTreeSet<i32> = self
                    .evdone
                    .iter()
                    .map(|e| self.ev[e].1)
                    .filter(|w| *w >= 0)
                    .collect();
                if bad.len() > self.f {
                    lvl = 3;
                }
                let cur = self.modes[k as usize + 1];
                let nm = if lvl > 0 {
                    self.quiet = 0;
                    cur.max(lvl)
                } else if cur > 0 && cur < 3 {
                    self.quiet += 1;
                    if self.quiet >= self.hold {
                        self.quiet = 0;
                        cur - 1
                    } else {
                        cur
                    }
                } else {
                    cur
                };
                self.modes.push(nm);
                if self.modes[self.ck as usize] == 3 {
                    self.halted = true;
                }
                for h in &p.hs {
                    self.un.remove(h);
                    self.done.insert(*h);
                    let kk = tx_key(&self.bodies[h].0);
                    self.reply(kk, h, 3);
                }
                self.hist.push((p.raw, vs));
                self.cv.remove(&k);
                self.cvoted.remove(&k);
                self.props = self.props.split_off(&(k + 1, 0));
                continue 'o;
            }
            return;
        }
    }
    fn on_ckv(&mut self, p: Vec<u8>) {
        if p.len() != 138 {
            return;
        }
        let v = u16a(&p);
        let k = u64a(&p[2..]);
        if (v as usize) >= self.n || k < self.ck || k > self.ck + 64 {
            return;
        }
        if !verify(&self.vpk[v as usize], &[b"C", &p[2..74]].concat(), &p[74..]) {
            self.c("bad_ckvote");
            return;
        }
        self.cv
            .entry(k)
            .or_default()
            .entry(p[2..74].to_vec())
            .or_default()
            .insert(v, p);
        self.try_ck();
    }
    fn tick(&mut self) {
        let el = self.ckt.elapsed();
        let k = self.ck;
        if el < self.cki {
            return;
        }
        let view = (el.as_millis() / self.vto.as_millis()) as u64;
        let mode = self.modes[k as usize].max(self.modes[k as usize + 1]);
        let es: Vec<H32> = self
            .ev
            .keys()
            .filter(|e| !self.evdone.contains(*e))
            .cloned()
            .collect();
        if (k + view) % self.n as u64 == self.net.id as u64
            && !self.cvoted.contains_key(&k)
            && !self.props.contains_key(&(k, view))
            && (!self.un.is_empty() || !es.is_empty() || mode > 0)
            && self.byz != "silent"
        {
            let hs: Vec<H32> = self.un.iter().cloned().collect();
            let mut p = k.to_le_bytes().to_vec();
            p.extend(view.to_le_bytes());
            p.extend((hs.len() as u32).to_le_bytes());
            p.extend((es.len() as u32).to_le_bytes());
            for h in hs.iter().chain(&es) {
                p.extend(h);
            }
            let s = sign(&self.sk, &sha(&[b"O", &p]));
            p.extend(s);
            self.net.cast(&frame(PROP, &p));
            self.on_prop(p);
        }
        if el > Duration::from_millis(1000) && self.lastreq.elapsed() > Duration::from_millis(500) {
            self.lastreq = Instant::now();
            self.net.cast(&frame(CKREQ, &k.to_le_bytes()));
            if let Some(v) = self.cvoted.get(&k) {
                for (_, p) in self.props.range((k, 0)..=(k, u64::MAX)) {
                    self.net.cast(&frame(PROP, &p.raw));
                }
                self.net.cast(&frame(CKV, v));
            }
            self.try_ck();
        }
    }
    fn flush(&mut self) {
        if !self.out.is_empty() && self.last.elapsed() >= self.fint {
            let e = std::mem::take(&mut self.out);
            let mut p = (self.net.id as u16).to_le_bytes().to_vec();
            p.extend(((e.len() / 40) as u32).to_le_bytes());
            p.extend(e);
            let d = sha(&[b"F", &p]);
            let mut s = sign(&self.sk, &d);
            if self.byz == "badsig" {
                s[5] ^= 7;
            }
            p.extend(s);
            self.net.cast(&frame(FRAME, &p));
            self.on_frame(p, true);
            self.last = Instant::now();
        }
        for (c, b) in std::mem::take(&mut self.replies) {
            if let Some(l) = self.net.clients.get(&c) {
                l.send(&frame(REPLY, &b));
            }
        }
    }
    fn dump(&self) -> String {
        let ap: BTreeMap<String, String> = self
            .ks
            .iter()
            .filter_map(|(k, s)| {
                s.applied.map(|h| {
                    (
                        k.to_string(),
                        h[..8].iter().map(|b| format!("{:02x}", b)).collect(),
                    )
                })
            })
            .collect();
        let full = ap.len() < 5000;
        let st = sha(&[&self
            .bal
            .iter()
            .flat_map(|b| b.to_le_bytes())
            .collect::<Vec<u8>>()]);
        serde_json::json!({"id": self.net.id, "applied_n": ap.len(), "applied": if full { ap } else { BTreeMap::new() }, "bal_sum": self.bal.iter().sum::<i64>(), "bal_min": self.bal.iter().min(), "bal": if self.bal.len() <= 300 { self.bal.clone() } else { vec![] }, "state": format!("{:x?}", &st[..6]), "ck": self.ck, "digs": self.digs, "modes": self.modes, "culprits": self.culprits, "halted": self.halted, "forks": self.forks, "cnt": self.cnt, "reach": self.reach, "cpu": cpu_s(), "ev": self.ev.values().map(|e| (e.0, e.1)).collect::<Vec<_>>() }).to_string()
    }
    pub fn run(mut self) {
        loop {
            let mut txs: Vec<(Tx, usize)> = vec![];
            let mut first = self.net.rx.recv_timeout(Duration::from_millis(1)).ok();
            let mut c = 0;
            while let Some(e) = first {
                match e {
                    Ev::Client(i, l) => {
                        self.net.clients.insert(i, l);
                    }
                    Ev::Msg {
                        role,
                        peer,
                        conn,
                        t,
                        p,
                    } => {
                        if !(role == 1 && peer < self.n && self.net.blocked[peer]) {
                            match t {
                                TX | BODY => {
                                    for x in p.chunks_exact(TXL) {
                                        txs.push((
                                            x.try_into().unwrap(),
                                            if role == 0 && t == TX { conn } else { 0 },
                                        ));
                                    }
                                }
                                FRAME => self.on_frame(p, false),
                                EVV | EVT => self.evidence(t, p),
                                PROP => self.on_prop(p),
                                CKV => self.on_ckv(p),
                                FETCH if p.len() == 32 && peer < self.n => {
                                    let h = h32(&p);
                                    if let Some((t, _)) = self.bodies.get(&h) {
                                        self.net.to(peer, &frame(BODY, t));
                                        let st = &self.ks[&tx_key(t)];
                                        if st.applied == Some(h) {
                                            for x in st.seen.iter().filter(|x| x.1 == h) {
                                                self.net.to(peer, &frame(FRAME, &x.2));
                                            }
                                        }
                                    }
                                }
                                CKREQ if p.len() == 8 && peer < self.n => {
                                    let k = u64a(&p) as usize;
                                    for (raw, vs) in self.hist.iter().skip(k).take(8) {
                                        self.net.to(peer, &frame(PROP, raw));
                                        for v in vs {
                                            self.net.to(peer, &frame(CKV, v));
                                        }
                                    }
                                }
                                DUMP => {
                                    let d = self.dump();
                                    if let Some(l) = self.net.clients.get(&conn) {
                                        l.send(&frame(DUMPR, d.as_bytes()));
                                    }
                                }
                                CTRL => {
                                    let s = String::from_utf8_lossy(&p).to_string();
                                    let (a, b) = s.split_once(' ').unwrap_or((&s, ""));
                                    match a {
                                        "byz" => self.byz = b.into(),
                                        "block" => {
                                            self.net.blocked = vec![false; self.n + 1];
                                            for j in
                                                b.split(',').filter_map(|x| x.parse::<usize>().ok())
                                            {
                                                self.net.blocked[j] = true;
                                            }
                                        }
                                        _ => {}
                                    }
                                }
                                _ => {}
                            }
                        }
                    }
                }
                c += 1;
                if c > 512 || txs.len() > 2048 {
                    break;
                }
                first = self.net.rx.try_recv().ok();
            }
            if !txs.is_empty() {
                let mut fresh = vec![];
                for (t, c) in txs {
                    if self.bodies.contains_key(&tx_hash(&t)) {
                        self.body(t, c);
                    } else {
                        fresh.push((t, c));
                    }
                }
                let v: Vec<Tx> = fresh.iter().map(|x| x.0).collect();
                for ((t, c), ok) in fresh.into_iter().zip(verify_txs(&v, &self.apk)) {
                    if ok {
                        self.body(t, c);
                    } else {
                        self.c("bad_tx_sig");
                    }
                }
            }
            self.flush();
            self.tick();
            if self.tried.elapsed() > Duration::from_millis(5) && !self.props.is_empty() {
                self.tried = Instant::now();
                self.try_ck();
            }
        }
    }
}
