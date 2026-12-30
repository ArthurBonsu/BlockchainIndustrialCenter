use crate::common::*;
use std::{
    collections::HashMap,
    io::BufReader,
    net::{TcpListener, TcpStream},
    sync::{mpsc, Arc},
    time::Duration,
};
pub enum Ev {
    Client(usize, Link),
    Msg {
        role: u8,
        peer: usize,
        conn: usize,
        t: u8,
        p: Vec<u8>,
    },
}
pub struct Net {
    pub id: usize,
    pub n: usize,
    pub peers: HashMap<usize, Link>,
    pub clients: HashMap<usize, Link>,
    pub blocked: Vec<bool>,
    pub rx: mpsc::Receiver<Ev>,
}
impl Net {
    pub fn start(id: usize, n: usize, port: u16, dl: Vec<Duration>) -> Net {
        let (q, rx) = mpsc::channel();
        let l = TcpListener::bind(addr(id, port)).expect("bind");
        std::thread::spawn(move || {
            let mut c = 0;
            for s in l.incoming() {
                let Ok(s) = s else { continue };
                c += 1;
                let cid = c;
                let q = q.clone();
                std::thread::spawn(move || {
                    let _ = s.set_nodelay(true);
                    let w = s.try_clone().unwrap();
                    let mut r = BufReader::with_capacity(1 << 17, s);
                    let Ok((t, h)) = read_msg(&mut r) else { return };
                    if t != HELLO || h.len() < 7 {
                        return;
                    }
                    let (role, peer) = (h[0], u16a(&h[1..]) as usize);
                    if role == 0 {
                        let d = f32::from_le_bytes(h[3..7].try_into().unwrap());
                        let _ = q.send(Ev::Client(
                            cid,
                            Link::new(w, Duration::from_secs_f32(d / 1e3)),
                        ));
                    }
                    while let Ok((t, p)) = read_msg(&mut r) {
                        if q.send(Ev::Msg {
                            role,
                            peer,
                            conn: cid,
                            t,
                            p,
                        })
                        .is_err()
                        {
                            return;
                        }
                    }
                });
            }
        });
        let mut peers = HashMap::new();
        for j in (0..n).filter(|j| *j != id) {
            loop {
                if let Ok(s) = TcpStream::connect(addr(j, port)) {
                    let _ = s.set_nodelay(true);
                    let k = Link::new(s, dl[j]);
                    let mut h = vec![1u8];
                    h.extend((id as u16).to_le_bytes());
                    h.extend([0; 4]);
                    k.send(&frame(HELLO, &h));
                    peers.insert(j, k);
                    break;
                }
                std::thread::sleep(Duration::from_millis(20));
            }
        }
        Net {
            id,
            n,
            peers,
            clients: HashMap::new(),
            blocked: vec![false; n + 1],
            rx,
        }
    }
    pub fn to(&self, j: usize, f: &Arc<Vec<u8>>) {
        if !self.blocked[j] {
            if let Some(l) = self.peers.get(&j) {
                l.send(f)
            }
        }
    }
    pub fn cast(&self, f: &Arc<Vec<u8>>) {
        for j in 0..self.n {
            if j != self.id {
                self.to(j, f)
            }
        }
    }
}
pub fn cpu_s() -> f64 {
    let s = std::fs::read_to_string("/proc/self/stat").unwrap();
    let f: Vec<&str> = s.rsplit(')').next().unwrap().split_whitespace().collect();
    (f[11].parse::<f64>().unwrap() + f[12].parse::<f64>().unwrap()) / 100.0
}
