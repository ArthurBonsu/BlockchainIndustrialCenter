mod block;
mod client;
mod common;
mod net;
mod stream;
use common::*;
fn main() {
    let m = std::env::args().nth(1).unwrap_or_default();
    if m == "client" {
        return client::run();
    }
    let n: usize = argn("n", "4");
    let id: usize = argn("id", "0");
    let net = net::Net::start(id, n, argn("port", "19000"), delays(&arg("delay", ""), n));
    if m == "stream" {
        stream::S::new(net).run()
    } else {
        block::P::new(net).run()
    }
}
