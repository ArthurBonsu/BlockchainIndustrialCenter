"""Launches validator processes, drives load, collects dumps. Same wire format as the Rust node."""
import subprocess, socket, struct, json, time, os, hashlib, threading
import numpy as np, pandas as pd
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
BIN=os.environ.get("STREBACOM_BIN", os.path.join(os.path.dirname(os.path.abspath(__file__)),"../validator/target/release/node"))
TX,FRAME,REPLY,FETCH,BODY,EVV,EVT,PROP,CKV,CKREQ,DUMP,DUMPR,CTRL,HELLO=range(1,15)
sha=lambda *p: hashlib.sha256(b"".join(p)).digest()
key=lambda l,i: Ed25519PrivateKey.from_private_bytes(sha(f"{l}{i}".encode()))
class Conn:
    def __init__(s,port,role=0,ident=0):
        s.s=socket.create_connection(("127.0.0.1",port)); s.s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1); s.rep=[]; s.dq=[]; s.send(HELLO,struct.pack("<BHf",role,ident,0.0)); threading.Thread(target=s.rd,daemon=True).start()
    def send(s,t,p=b""):
        try: s.s.sendall(struct.pack("<IB",len(p)+1,t)+p)
        except OSError: pass
    def rd(s):
        f=s.s.makefile("rb")
        try:
            while True:
                h=f.read(5)
                if len(h)<5: return
                n,t=struct.unpack("<IB",h); p=f.read(n-1)
                if t==REPLY:
                    now=time.time()
                    for i in range(0,len(p),17): k,hh,tier=struct.unpack("<Q8sB",p[i:i+17]); s.rep.append((now,k,hh.hex(),tier))
                elif t==DUMPR: s.dq.append(json.loads(p))
        except (OSError,ValueError): return
class Cluster:
    port0=21000
    def __init__(s,n,proto="stream",delay=None,**kw):
        Cluster.port0=21000+(Cluster.port0-21000+n+3)%20000; s.n=n; s.port=Cluster.port0; s.proto=proto; s.kw=kw; s.f=(n-1)//3
        s.p=[subprocess.Popen([BIN,proto,"--id",str(i),"--n",str(n),"--port",str(s.port)]+(["--delay",",".join(map(str,delay[i]))] if delay is not None else [])+[x for k,v in kw.items() for x in (f"--{k}",str(v))],stderr=subprocess.DEVNULL) for i in range(n)]
        s.c=[]
        for i in range(n):
            for _ in range(500):
                try: s.c.append(Conn(s.port+i)); break
                except OSError: time.sleep(.02)
        s.dumps()
    def dump(s,i,to=20):
        k=len(s.c[i].dq); s.c[i].send(DUMP); t=time.time()
        while len(s.c[i].dq)==k:
            if time.time()-t>to: raise TimeoutError(f"node {i} dead={s.p[i].poll()}")
            time.sleep(.002)
        return s.c[i].dq[-1]
    def dumps(s,skip=()): return {i:s.dump(i) for i in range(s.n) if i not in skip and s.p[i].poll() is None}
    def ctrl(s,i,m): s.c[i].send(CTRL,m.encode())
    def kill(s,i): s.p[i].kill(); s.p[i].wait()
    def stop(s):
        for p in s.p: p.kill()
        for p in s.p: p.wait()
        for c in s.c: c.s.close()
    def load(s,rate,dur,cdelay=None,events=(),drain=3,seed=1,out="out.csv"):
        a=[BIN,"client","--n",str(s.n),"--port",str(s.port),"--rate",str(rate),"--dur",str(dur),"--drain",str(drain),"--seed",str(seed),"--out",out,"--accts",str(s.kw.get("accts",1000))]
        dead=[i for i in range(s.n) if s.p[i].poll() is not None]
        if dead: a+=["--dead",",".join(map(str,dead))]
        if cdelay is not None: a+=["--delay",",".join(map(str,cdelay))]
        p=subprocess.Popen(a); t=time.time()
        for at,fn in events: time.sleep(max(0,t+at-time.time())); fn()
        if p.wait(): raise RuntimeError("client")
        return pd.read_csv(out)
def summ(d,warm,dur):
    w=d[(d.sched>=warm)&(d.sched<dur)]; r={}
    r["offered"]=len(w)/(dur-warm); r["cert_tps"]=((d.cert>=warm)&(d.cert<dur)).sum()/(dur-warm); r["done"]=w.cert.notna().mean()
    for k in ("prov","cert","ckpt"):
        l=((w[k]-w.sched)*1e3).dropna(); 
        for q in (50,95,99): r[f"{k}_p{q}"]=np.percentile(l,q) if len(l) else np.nan
    return r
sks={}
def tx(src,seq,dst,amt,signer=None):
    b=struct.pack("<IIIQ",src,seq,dst,amt); i=src if signer is None else signer; k=sks.setdefault(i,key("acct",i)); return b+k.sign(b"T"+b)
th=lambda t: sha(b"T",t[:20])
def vframe(v,entries,signer=None):
    p=struct.pack("<HI",v,len(entries))+b"".join(struct.pack("<Q",k)+h for k,h in entries); return p+key("val",v if signer is None else signer).sign(sha(b"F",p))
