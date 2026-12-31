"""Runs the public HotStuff implementation (github.com/asonnino/hotstuff, commit 082d36d, 2-chain variant) with the
same link delays, load and warm-up as perf.py. Apply link_delay.patch to it, build with
`cargo build --release --features benchmark`, and set HOTSTUFF_BIN to target/release.

Latency of a sampled transaction = commit time in the log of the validator that the client talks to, minus send time,
plus the two client legs. This favors HotStuff: one validator's word is enough, whereas Strebacom clients wait for f+1.
HotStuff transactions carry no signature to verify, which favors it too."""
import subprocess, os, re, json, time, shutil, sys, itertools, datetime
import numpy as np, pandas as pd
BIN=os.environ.get("HOTSTUFF_BIN","/tmp/hs/hotstuff/target/release"); W,D=2.0,10.0
REG=["US-East","US-West","Europe","S.America","Japan","SE Asia","S.Africa"]
G=np.array([[0,32,42,58,75,108,115],[32,0,68,88,52,85,142],[42,68,0,95,110,80,78],[58,88,95,0,130,160,170],[75,52,110,130,0,35,180],[108,85,80,160,35,0,160],[115,142,78,170,180,160,0]],float)
T=lambda s: datetime.datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
base=10000                                      # below the ephemeral port range (32768+), or a validator may fail to bind
def run(n,delay,client=0,cd=0.0,rate=200,dur=D,kill=None,timeout=1500,tmp="/tmp/hsrun"):
    global base; base=10000+(base-10000+10*n+10)%20000
    shutil.rmtree(tmp,ignore_errors=True); os.makedirs(tmp); names=[]
    for i in range(n):
        subprocess.run([f"{BIN}/node","keys","--filename",f"{tmp}/k{i}"],check=True); names.append(json.load(open(f"{tmp}/k{i}"))["name"])
    ad=lambda i,k: f"127.0.0.1:{base+10*i+k}"
    json.dump({"consensus":{"authorities":{x:{"stake":1,"address":ad(i,0)} for i,x in enumerate(names)},"epoch":1},
      "mempool":{"authorities":{x:{"stake":1,"transactions_address":ad(i,1),"mempool_address":ad(i,2)} for i,x in enumerate(names)},"epoch":1}},open(f"{tmp}/c","w"))
    json.dump({"consensus":{"timeout_delay":timeout,"sync_retry_delay":10000},"mempool":{"gc_depth":50,"sync_retry_delay":5000,"sync_retry_nodes":3,"batch_size":15000,"max_batch_delay":5}},open(f"{tmp}/p","w"))
    P=[]
    try:
        for i in range(n):
            e=dict(os.environ,HS_BASE=str(base),HS_DELAYS=",".join(map(str,delay[i])))
            P.append(subprocess.Popen([f"{BIN}/node","-vv","run","--keys",f"{tmp}/k{i}","--committee",f"{tmp}/c","--store",f"{tmp}/db{i}","--parameters",f"{tmp}/p"],stderr=open(f"{tmp}/n{i}.log","w"),env=e))
        time.sleep(3+2*timeout/1000)                       # HotStuff times out once while links come up
        C=subprocess.Popen([f"{BIN}/client",ad(client,1),"--size","84","--rate",str(rate),"--timeout","0"],stderr=open(f"{tmp}/cl.log","w")); P.append(C); t0=time.time()
        if kill is not None: time.sleep(kill[0]); P[kill[1]].kill()
        time.sleep(max(0,t0+dur-time.time())); C.kill(); time.sleep(4)
        dead=[i for i in range(n) if P[i].poll() is not None or 'panicked' in open(f"{tmp}/n{i}.log").read()]
        if set(dead)-({kill[1]} if kill else set()): raise RuntimeError(f"validators {dead} did not run")
    finally:
        for p in P: p.kill()
        for p in P: p.wait()
    cl=open(f"{tmp}/cl.log").read(); lg=open(f"{tmp}/n{client}.log").read()
    s0=T(re.search(r"\[(\S+Z) .*Start sending",cl)[1]); sent={int(k):T(t) for t,k in re.findall(r"\[(\S+Z) .*sample transaction (\d+)",cl)}
    com={}
    for t,d in re.findall(r"\[(\S+Z) .*Committed B\d+ -> ([^ ]+=)",lg): com.setdefault(d,T(t))
    batch={int(k):d for d,k in re.findall(r"Batch ([^ ]+) contains sample tx (\d+)",lg)}
    x=pd.DataFrame([(sent[k]-s0,com.get(batch.get(k),np.nan)-s0+2*cd/1e3) for k in sorted(sent)],columns=["sched","cert"])
    return x[x.sched<dur],len(re.findall("Timeout reached",lg))
def summ(x,**k):
    w=x[x.sched>=W]; l=1e3*(w.cert-w.sched); g=np.diff(np.sort(w.cert.dropna())) if w.cert.notna().sum()>1 else [np.nan]
    return dict(k,samples=len(w),done=w.cert.notna().mean(),cert_p50=l.median(),cert_p95=l.quantile(.95),cert_p99=l.quantile(.99),max_ms=l.max(),over500=int((l>500).sum()),maxgap_ms=1e3*np.max(g),proto="hotstuff")
def uni(n,d): return [[0 if i==j else d for j in range(n)] for i in range(n)]
def main(which,out,**kw):
    R=[]
    def add(x,to,**k): R.append(summ(x,timeouts=to,exp=which,**k)); pd.DataFrame(R).to_csv(out,index=False); print(R[-1],flush=True)
    if which=="delay":
        for s,d in itertools.product((1,2,3),(0,10,25,50,100)): add(*run(7,uni(7,d),cd=d),seed=s,d=d,n=7)
    if which=="size":
        for s,n in itertools.product((1,2,3),(4,7,10,13,16)): add(*run(n,uni(n,25),cd=25,rate=60),seed=s,n=n)
    if which=="geo":
        for r,s in itertools.product(range(7),(1,2)): add(*run(7,G.tolist(),client=r,cd=1),seed=s,region=REG[r],n=7)
    if which=="crash":
        for s in (1,2,3,4,5):
            x,to=run(7,uni(7,25),client=1,cd=25,dur=12.0,kill=(5.4,0)); x.to_csv(os.path.join(os.path.dirname(os.path.abspath(out)),f"crash_hotstuff_{s}.csv"),index=False); add(x,to,seed=s,n=7)
if __name__=="__main__": main(sys.argv[1],sys.argv[2])
