// Open-loop load generator. Latency is taken from the scheduled send time; a tier counts once f+1 validators report it.
use crate::common::*;
use rand::{rngs::StdRng, Rng, SeedableRng};
use std::{
    collections::HashMap,
    io::BufReader,
    io::Write,
    net::TcpStream,
    sync::mpsc,
    time::{Duration, Instant},
};
pub fn run() {
    let n: usize = argn("n", "4");
    let port: u16 = argn("port", "19000");
    let ac: u32 = argn("accts", "1000");
    let rate: f64 = argn("rate", "100");
    let dur: f64 = argn("dur", "10");
    let drain: f64 = argn("drain", "3");
    let need = (n - 1) / 3 + 1;
    let ds = arg("delay", "");
    let dl = delays(&ds, n);
    let mut r = StdRng::seed_from_u64(argn("seed", "1"));
    let dead: Vec<usize> = arg("dead", "")
        .split(',')
        .filter_map(|x| x.parse().ok())
        .collect();
    let sks: Vec<_> = (0..ac as usize).map(|i| key("acct", i)).collect();
    let mut sched = vec![];
    let mut t = 0.0;
    let mut i = 0u32;
    while {
        t += -(1.0 - r.gen::<f64>()).ln() / rate;
        t < dur
    } {
        let s = i % ac;
        sched.push((
            t,
            mk_tx(
                &sks[s as usize],
                s,
                i / ac,
                (s + 1 + r.gen_range(0..ac - 1)) % ac,
                1,
            ),
        ));
        i += 1;
    }
    let (q, rx) = mpsc::channel::<(Instant, usize, Vec<u8>)>();
    let mut ls = vec![];
    for j in (0..n).filter(|j| !dead.contains(j)) {
        let s = TcpStream::connect(addr(j, port)).unwrap();
        let _ = s.set_nodelay(true);
        let l = Link::new(s.try_clone().unwrap(), dl[j]);
        let mut h = vec![0u8, 0, 0];
        h.extend(((dl[j].as_secs_f64() * 1e3) as f32).to_le_bytes());
        l.send(&frame(HELLO, &h));
        ls.push(l);
        let q = q.clone();
        std::thread::spawn(move || {
            let mut b = BufReader::new(s);
            while let Ok((t, p)) = read_msg(&mut b) {
                if t == REPLY && q.send((Instant::now(), j, p)).is_err() {
                    return;
                }
            }
        });
    }
    std::thread::sleep(Duration::from_millis(400));
    let idx: HashMap<(u64, u64), usize> = sched
        .iter()
        .enumerate()
        .map(|(i, x)| ((tx_key(&x.1), u64a(&tx_hash(&x.1))), i))
        .collect();
    let t0 = Instant::now();
    let m = sched.len();
    let sch: Vec<(f64, Tx)> = sched.clone();
    let snd = std::thread::spawn(move || {
        let mut i = 0;
        while i < sch.len() {
            let now = t0.elapsed().as_secs_f64();
            let mut b = vec![];
            while i < sch.len() && sch[i].0 <= now && b.len() < 1000 * TXL {
                b.extend(sch[i].1);
                i += 1;
            }
            if b.is_empty() {
                std::thread::sleep(Duration::from_secs_f64(
                    (sch[i].0 - now).clamp(0.0002, 0.05),
                ));
            } else {
                let f = frame(TX, &b);
                for l in &ls {
                    l.send(&f);
                }
            }
        }
        std::thread::sleep(Duration::from_secs_f64(1000.0));
    });
    let mut c = vec![[0u64; 4]; m];
    let mut done = vec![[f64::NAN; 4]; m];
    loop {
        let left = dur + drain - t0.elapsed().as_secs_f64();
        if left <= 0.0 {
            break;
        }
        let Ok((at, j, p)) = rx.recv_timeout(Duration::from_secs_f64(left)) else {
            break;
        };
        for e in p.chunks_exact(17) {
            if let Some(&i) = idx.get(&(u64a(e), u64a(&e[8..]))) {
                let k = e[16] as usize;
                c[i][k] |= 1 << j;
                if c[i][k].count_ones() as usize == need && done[i][k].is_nan() {
                    done[i][k] = (at - t0).as_secs_f64();
                }
            }
        }
    }
    let mut o =
        std::io::BufWriter::new(std::fs::File::create(arg("out", "/tmp/sbc/out.csv")).unwrap());
    writeln!(o, "sched,prov,cert,ckpt").unwrap();
    for i in 0..m {
        writeln!(
            o,
            "{:.6},{:.6},{:.6},{:.6}",
            sched[i].0, done[i][1], done[i][2], done[i][3]
        )
        .unwrap();
    }
    o.flush().unwrap();
    drop(snd);
    std::process::exit(0);
}
