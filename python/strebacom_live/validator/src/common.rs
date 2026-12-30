// Shared wire format, crypto and delayed links. Research testnet code; keys are deterministic.
use ed25519_dalek::{verify_batch, Signature, Signer, SigningKey, VerifyingKey};
use sha2::{Digest, Sha256};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::{mpsc, Arc};
use std::time::{Duration, Instant};
pub type H32 = [u8; 32];
pub const TX: u8 = 1;
pub const FRAME: u8 = 2;
pub const REPLY: u8 = 3;
pub const FETCH: u8 = 4;
pub const BODY: u8 = 5;
pub const EVV: u8 = 6;
pub const EVT: u8 = 7;
pub const PROP: u8 = 8;
pub const CKV: u8 = 9;
pub const CKREQ: u8 = 10;
pub const DUMP: u8 = 11;
pub const DUMPR: u8 = 12;
pub const CTRL: u8 = 13;
pub const HELLO: u8 = 14;
pub const PP: u8 = 20;
pub const PRE: u8 = 21;
pub const COM: u8 = 22;
pub const VC: u8 = 23;
pub const TXL: usize = 84;
pub fn sha(parts: &[&[u8]]) -> H32 {
    let mut h = Sha256::new();
    for p in parts {
        h.update(p);
    }
    let mut o = [0u8; 32];
    o.copy_from_slice(&h.finalize());
    o
}
pub fn key(label: &str, i: usize) -> SigningKey {
    SigningKey::from_bytes(&sha(&[format!("{}{}", label, i).as_bytes()]))
}
pub fn u16a(b: &[u8]) -> u16 {
    u16::from_le_bytes(b[..2].try_into().unwrap())
}
pub fn u32a(b: &[u8]) -> u32 {
    u32::from_le_bytes(b[..4].try_into().unwrap())
}
pub fn u64a(b: &[u8]) -> u64 {
    u64::from_le_bytes(b[..8].try_into().unwrap())
}
pub fn h32(b: &[u8]) -> H32 {
    b[..32].try_into().unwrap()
}
pub fn verify(pk: &VerifyingKey, msg: &[u8], sig: &[u8]) -> bool {
    match Signature::from_slice(sig) {
        Ok(s) => pk.verify_strict(msg, &s).is_ok(),
        _ => false,
    }
}
pub fn sign(sk: &SigningKey, m: &[u8]) -> [u8; 64] {
    sk.sign(m).to_bytes()
}
pub type Tx = [u8; TXL];
pub fn tx_key(t: &[u8]) -> u64 {
    ((u32a(t) as u64) << 32) | u32a(&t[4..]) as u64
}
pub fn tx_hash(t: &[u8]) -> H32 {
    sha(&[b"T", &t[..20]])
}
pub fn tx_msg(t: &[u8]) -> [u8; 21] {
    let mut m = [b'T'; 21];
    m[1..].copy_from_slice(&t[..20]);
    m
}
pub fn mk_tx(sk: &SigningKey, src: u32, seq: u32, dst: u32, amt: u64) -> Tx {
    let mut t = [0u8; TXL];
    t[..4].copy_from_slice(&src.to_le_bytes());
    t[4..8].copy_from_slice(&seq.to_le_bytes());
    t[8..12].copy_from_slice(&dst.to_le_bytes());
    t[12..20].copy_from_slice(&amt.to_le_bytes());
    let s = sign(sk, &tx_msg(&t));
    t[20..].copy_from_slice(&s);
    t
}
/// Batch-verify client signatures; on failure isolate the bad ones one by one.
pub fn verify_txs(txs: &[Tx], apk: &[VerifyingKey]) -> Vec<bool> {
    let ok: Vec<bool> = txs
        .iter()
        .map(|t| (u32a(t) as usize) < apk.len() && (u32a(&t[8..]) as usize) < apk.len())
        .collect();
    if txs.len() > 3 && ok.iter().all(|x| *x) {
        let ms: Vec<[u8; 21]> = txs.iter().map(|t| tx_msg(t)).collect();
        let mr: Vec<&[u8]> = ms.iter().map(|m| &m[..]).collect();
        let ss: Vec<Signature> = txs
            .iter()
            .map(|t| Signature::from_bytes(&t[20..].try_into().unwrap()))
            .collect();
        let ks: Vec<VerifyingKey> = txs.iter().map(|t| apk[u32a(t) as usize]).collect();
        if verify_batch(&mr, &ss, &ks).is_ok() {
            return ok;
        }
    }
    txs.iter()
        .zip(ok)
        .map(|(t, o)| o && verify(&apk[u32a(t) as usize], &tx_msg(t), &t[20..]))
        .collect()
}
pub fn frame(t: u8, p: &[u8]) -> Arc<Vec<u8>> {
    let mut v = Vec::with_capacity(p.len() + 5);
    v.extend(((p.len() + 1) as u32).to_le_bytes());
    v.push(t);
    v.extend(p);
    Arc::new(v)
}
pub fn read_msg(s: &mut impl Read) -> std::io::Result<(u8, Vec<u8>)> {
    let mut l = [0u8; 5];
    s.read_exact(&mut l)?;
    let n = u32a(&l) as usize;
    if n == 0 || n > 64 << 20 {
        return Err(std::io::ErrorKind::InvalidData.into());
    }
    let mut p = vec![0u8; n - 1];
    s.read_exact(&mut p)?;
    Ok((l[4], p))
}
/// FIFO link with an emulated one-way delay, enforced in the writer thread.
#[derive(Clone)]
pub struct Link {
    q: mpsc::Sender<(Instant, Arc<Vec<u8>>)>,
    pub delay: Duration,
}
impl Link {
    pub fn new(s: TcpStream, delay: Duration) -> Link {
        let (q, r) = mpsc::channel::<(Instant, Arc<Vec<u8>>)>();
        std::thread::spawn(move || {
            let mut s = s;
            while let Ok((at, d)) = r.recv() {
                let now = Instant::now();
                if at > now {
                    std::thread::sleep(at - now);
                }
                if s.write_all(&d).is_err() {
                    break;
                }
            }
        });
        Link { q, delay }
    }
    pub fn send(&self, d: &Arc<Vec<u8>>) {
        let _ = self.q.send((Instant::now() + self.delay, d.clone()));
    }
}
pub fn arg(name: &str, def: &str) -> String {
    let a: Vec<String> = std::env::args().collect();
    let k = format!("--{}", name);
    a.iter()
        .position(|x| *x == k)
        .and_then(|i| a.get(i + 1))
        .cloned()
        .unwrap_or(def.into())
}
pub fn argn<T: std::str::FromStr>(name: &str, def: &str) -> T {
    arg(name, def).parse().ok().expect(name)
}
pub fn delays(s: &str, n: usize) -> Vec<Duration> {
    let v: Vec<f64> = s.split(',').filter_map(|x| x.parse().ok()).collect();
    (0..n)
        .map(|i| Duration::from_secs_f64(v.get(i).copied().unwrap_or(0.0) / 1e3))
        .collect()
}
/// Address of validator j: --hosts a,b,c (all on --port), or loopback with one port per validator.
pub fn addr(j: usize, port: u16) -> (String, u16) {
    let h = arg("hosts", "");
    if h.is_empty() {
        ("127.0.0.1".into(), port + j as u16)
    } else {
        (h.split(',').nth(j).expect("hosts").to_string(), port)
    }
}
