// Baseline: pipelined PBFT-style leader-based block protocol on the same crypto, links and client.
use crate::{common::*, net::*};
use ed25519_dalek::{SigningKey, VerifyingKey};
use std::{
    collections::{BTreeMap, HashMap, HashSet, VecDeque},
    time::{Duration, Instant},
};
#[derive(Default)]
struct B {
    txs: Option<Vec<Tx>>,
    dig: H32,
    pre: HashMap<H32, HashSet<u16>>,
    com: HashMap<H32, HashSet<u16>>,
    sent: bool,
}
pub struct P {
    net: Net,
    sk: SigningKey,
    vpk: Vec<VerifyingKey>,
    apk: Vec<VerifyingKey>,
    n: usize,
    q: usize,
    view: u64,
    voted: u64,
    next: u64,
    exec: u64,
    bs: BTreeMap<u64, B>,
    pool: VecDeque<H32>,
    bodies: HashMap<H32, (Tx, usize)>,
    inblk: HashSet<H32>,
    open: HashSet<H32>,
    exd: HashSet<H32>,
    bal: Vec<i64>,
    nseq: Vec<u32>,
    last: Instant,
    prog: Instant,
    fint: Duration,
    vto: Duration,
    vcs: HashMap<u64, HashMap<u16, Vec<(u64, Vec<Tx>)>>>,
    replies: HashMap<usize, Vec<u8>>,
    early: Vec<(u64, u8, Vec<u8>)>,
    blocks: u64,
}
impl P {
    pub fn new(net: Net) -> P {
        let n = net.n;
        let f = (n - 1) / 3;
        let ac: usize = argn("accts", "1000");
        let now = Instant::now();
        P {
            sk: key("val", net.id),
            vpk: (0..n).map(|i| key("val", i).verifying_key()).collect(),
            apk: (0..ac).map(|i| key("acct", i).verifying_key()).collect(),
            n,
            q: argn("q", &((n + f + 2) / 2).to_string()),
            view: 0,
            voted: 0,
            next: 1,
            exec: 0,
            bs: BTreeMap::new(),
            pool: VecDeque::new(),
            bodies: HashMap::new(),
            inblk: HashSet::new(),
            open: HashSet::new(),
            exd: HashSet::new(),
            bal: vec![argn("bal", "1000000"); ac],
            nseq: vec![0; ac],
            last: now,
            prog: now,
            fint: Duration::from_micros(argn("fint", "5000")),
            vto: Duration::from_millis(argn("vto", "1500")),
            vcs: HashMap::new(),
            replies: HashMap::new(),
            early: vec![],
            blocks: 0,
            net,
        }
    }
    fn leader(&self) -> usize {
        (self.view % self.n as u64) as usize
    }
    fn propose(&mut self, h: u64, txs: Vec<Tx>) {
        let mut p = self.view.to_le_bytes().to_vec();
        p.extend(h.to_le_bytes());
        for t in &txs {
            p.extend(t);
        }
        let s = sign(&self.sk, &sha(&[b"P", &p]));
        p.extend(s);
        self.net.cast(&frame(PP, &p));
        self.pp(h, txs);
    }
    fn pp(&mut self, h: u64, txs: Vec<Tx>) {
        let v = self.view;
        let b = self.bs.entry(h).or_default();
        if b.txs.is_some() || h <= self.exec {
            return;
        }
        b.dig = sha(&[&v.to_le_bytes(), &h.to_le_bytes(), &txs.concat()]);
        let d = b.dig;
        for t in &txs {
            self.inblk.insert(tx_hash(t));
        }
        b.txs = Some(txs);
        self.cast(PRE, h, d);
        self.adv(h);
    }
    fn cast(&mut self, t: u8, h: u64, d: H32) {
        let mut p = (self.net.id as u16).to_le_bytes().to_vec();
        p.extend(self.view.to_le_bytes());
        p.extend(h.to_le_bytes());
        p.extend(d);
        let s = sign(&self.sk, &[&[t], &p[..]].concat());
        p.extend(s);
        self.net.cast(&frame(t, &p));
        let me = self.net.id as u16;
        let b = self.bs.entry(h).or_default();
        if t == PRE { &mut b.pre } else { &mut b.com }
            .entry(d)
            .or_default()
            .insert(me);
    }
    fn adv(&mut self, h: u64) {
        let q = self.q;
        let Some(b) = self.bs.get_mut(&h) else { return };
        if b.txs.is_none() {
            return;
        }
        let d = b.dig;
        if !b.sent && b.pre.get(&d).map_or(0, |s| s.len()) >= q {
            b.sent = true;
            self.cast(COM, h, d);
        }
        loop {
            let e = self.exec + 1;
            let Some(b) = self.bs.get(&e) else { return };
            if b.txs.is_none() || !b.sent || b.com.get(&b.dig).map_or(0, |s| s.len()) < q {
                return;
            }
            let txs = self.bs.remove(&e).unwrap().txs.unwrap();
            self.exec = e;
            self.blocks += 1;
            self.prog = Instant::now();
            for t in txs {
                let h = tx_hash(&t);
                if !self.exd.insert(h) {
                    continue;
                }
                self.open.remove(&h);
                let (s, d, a) = (
                    u32a(&t) as usize,
                    u32a(&t[8..]) as usize,
                    u64a(&t[12..]) as i64,
                );
                if self.nseq[s] == u32a(&t[4..]) && self.bal[s] >= a {
                    self.nseq[s] += 1;
                    self.bal[s] -= a;
                    self.bal[d] += a;
                }
                if let Some((_, c)) = self.bodies.get(&h) {
                    if *c > 0 {
                        let r = self.replies.entry(*c).or_default();
                        r.extend(tx_key(&t).to_le_bytes());
                        r.extend(&h[..8]);
                        r.push(2);
                    }
                }
            }
        }
    }
    fn check(&mut self, txs: Vec<(Tx, usize)>) {
        let mut f = vec![];
        for (t, c) in txs {
            let h = tx_hash(&t);
            match self.bodies.get_mut(&h) {
                Some(b) => {
                    if c > 0 {
                        b.1 = c;
                        if self.exd.contains(&h) {
                            let r = self.replies.entry(c).or_default();
                            r.extend(tx_key(&t).to_le_bytes());
                            r.extend(&h[..8]);
                            r.push(2);
                        }
                    }
                }
                None => f.push((t, c, h)),
            }
        }
        if f.is_empty() {
            return;
        }
        let v: Vec<Tx> = f.iter().map(|x| x.0).collect();
        for ((t, c, h), ok) in f.into_iter().zip(verify_txs(&v, &self.apk)) {
            if ok {
                if self.bodies.insert(h, (t, c)).is_none() {
                    if self.open.is_empty() {
                        self.prog = Instant::now();
                    }
                    self.open.insert(h);
                    self.pool.push_back(h);
                }
            }
        }
    }
    fn on(&mut self, t: u8, p: Vec<u8>) {
        match t {
            PP => {
                if p.len() < 80 {
                    return;
                }
                let v = u64a(&p);
                if v > self.view {
                    self.early.push((v, t, p));
                    return;
                }
                if v < self.view {
                    return;
                }
                let e = p.len() - 64;
                if !verify(&self.vpk[self.leader()], &sha(&[b"P", &p[..e]]), &p[e..]) {
                    return;
                }
                let txs: Vec<Tx> = p[16..e]
                    .chunks_exact(TXL)
                    .map(|x| x.try_into().unwrap())
                    .collect();
                self.check(txs.iter().map(|t| (*t, 0)).collect());
                if txs.iter().any(|t| !self.bodies.contains_key(&tx_hash(t))) {
                    return;
                }
                self.pp(u64a(&p[8..]), txs);
            }
            PRE | COM => {
                if p.len() != 114 {
                    return;
                }
                let v = u64a(&p[2..]);
                if v > self.view {
                    self.early.push((v, t, p));
                    return;
                }
                let i = u16a(&p);
                let h = u64a(&p[10..]);
                if v < self.view || h <= self.exec || i as usize >= self.n {
                    return;
                }
                let d = h32(&p[18..]);
                let q = self.q;
                {
                    let b = self.bs.entry(h).or_default();
                    let s = if t == PRE { &b.pre } else { &b.com };
                    if s.get(&d).map_or(0, |x| x.len()) >= q {
                        return;
                    }
                }
                if !verify(&self.vpk[i as usize], &[&[t], &p[..50]].concat(), &p[50..]) {
                    return;
                }
                let b = self.bs.entry(h).or_default();
                if t == PRE { &mut b.pre } else { &mut b.com }
                    .entry(d)
                    .or_default()
                    .insert(i);
                self.adv(h);
            }
            VC => {
                if p.len() < 74 {
                    return;
                }
                let e = p.len() - 64;
                let i = u16a(&p);
                if i as usize >= self.n
                    || !verify(&self.vpk[i as usize], &sha(&[b"V", &p[..e]]), &p[e..])
                {
                    return;
                }
                let v = u64a(&p[2..]);
                let mut o = 10;
                let mut l = vec![];
                while o + 12 <= e {
                    let h = u64a(&p[o..]);
                    let c = u32a(&p[o + 8..]) as usize;
                    o += 12;
                    l.push((
                        h,
                        p[o..o + c * TXL]
                            .chunks_exact(TXL)
                            .map(|x| x.try_into().unwrap())
                            .collect(),
                    ));
                    o += c * TXL;
                }
                self.vc(v, i, l);
            }
            _ => {}
        }
    }
    fn vc(&mut self, v: u64, i: u16, l: Vec<(u64, Vec<Tx>)>) {
        if v <= self.view {
            return;
        }
        self.vcs.entry(v).or_default().insert(i, l);
        if self.vcs[&v].len() < self.q {
            return;
        }
        self.view = v;
        self.voted = v;
        self.prog = Instant::now();
        let m = self.vcs.remove(&v).unwrap();
        self.bs.clear();
        self.inblk.clear();
        let re: BTreeMap<u64, Vec<Tx>> = m
            .into_values()
            .flatten()
            .filter(|x| x.0 > self.exec)
            .collect();
        if self.leader() == self.net.id {
            self.next = self.exec + 1;
            let hi = re.keys().max().copied().unwrap_or(self.exec);
            while self.next <= hi {
                let h = self.next;
                self.next += 1;
                let t = re.get(&h).cloned().unwrap_or_default();
                self.propose(h, t);
            }
        }
        self.pool = self
            .open
            .iter()
            .filter(|h| !self.inblk.contains(*h))
            .cloned()
            .collect();
        let mut o: Vec<H32> = self.pool.drain(..).collect();
        o.sort_by_key(|h| tx_key(&self.bodies[h].0) as u32);
        self.pool = o.into();
        for (_, t, p) in std::mem::take(&mut self.early) {
            self.on(t, p);
        }
    }
    fn tick(&mut self) {
        if self.leader() == self.net.id
            && self.last.elapsed() >= self.fint
            && self.next - self.exec <= 64
            && !self.pool.is_empty()
        {
            let mut txs = vec![];
            while txs.len() < 4000 {
                let Some(h) = self.pool.pop_front() else {
                    break;
                };
                if self.inblk.contains(&h) || self.exd.contains(&h) {
                    continue;
                }
                txs.push(self.bodies[&h].0);
            }
            if !txs.is_empty() {
                self.last = Instant::now();
                let h = self.next;
                self.next += 1;
                self.propose(h, txs);
            }
        }
        if !self.open.is_empty() && self.prog.elapsed() > self.vto {
            let v = self.view.max(self.voted) + 1;
            self.voted = v;
            self.prog = Instant::now();
            let l: Vec<(u64, Vec<Tx>)> = self
                .bs
                .iter()
                .filter(|(_, b)| b.sent && b.txs.is_some())
                .map(|(h, b)| (*h, b.txs.clone().unwrap()))
                .collect();
            let mut p = (self.net.id as u16).to_le_bytes().to_vec();
            p.extend(v.to_le_bytes());
            for (h, t) in &l {
                p.extend(h.to_le_bytes());
                p.extend((t.len() as u32).to_le_bytes());
                p.extend(t.concat());
            }
            let s = sign(&self.sk, &sha(&[b"V", &p]));
            p.extend(s);
            self.net.cast(&frame(VC, &p));
            self.vc(v, self.net.id as u16, l);
        }
    }
    pub fn run(mut self) {
        loop {
            let mut txs = vec![];
            let mut e = self.net.rx.recv_timeout(Duration::from_millis(1)).ok();
            let mut c = 0;
            while let Some(x) = e {
                match x {
                    Ev::Client(i, l) => {
                        self.net.clients.insert(i, l);
                    }
                    Ev::Msg {
                        role, conn, t, p, ..
                    } => match t {
                        TX if role == 0 => {
                            for x in p.chunks_exact(TXL) {
                                txs.push((x.try_into().unwrap(), conn));
                            }
                        }
                        DUMP => {
                            let d = serde_json::json!({"id": self.net.id, "applied_n": self.exec, "blocks": self.blocks, "txs": self.exd.len(), "view": self.view, "bal_sum": self.bal.iter().sum::<i64>(), "state": format!("{:x?}", &sha(&[&self.bal.iter().flat_map(|b| b.to_le_bytes()).collect::<Vec<u8>>()])[..6]), "cpu": cpu_s()}).to_string();
                            self.net.clients[&conn].send(&frame(DUMPR, d.as_bytes()));
                        }
                        _ => self.on(t, p),
                    },
                }
                c += 1;
                if c > 512 || txs.len() > 2048 {
                    break;
                }
                e = self.net.rx.try_recv().ok();
            }
            self.check(txs);
            self.tick();
            for (c, b) in std::mem::take(&mut self.replies) {
                if let Some(l) = self.net.clients.get(&c) {
                    l.send(&frame(REPLY, &b));
                }
            }
        }
    }
}
