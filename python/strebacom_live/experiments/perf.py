from lab import *
import sys, itertools
W,D=2.0,10.0
def uni(n,d): return [[0 if i==j else d for j in range(n)] for i in range(n)]
def one(exp,n,proto,rate,delay,cd,seed,dur=D,events=None,keep=None,**k):
    c=Cluster(n,proto,delay=delay,**k)
    try:
        x=c.load(rate,dur,cdelay=cd,seed=seed,events=[(t,lambda i=i:c.kill(i)) for t,i in (events or [])],drain=4)
        L=c.dumps(); r=summ(x,W,dur); r.update(exp=exp,n=n,proto=proto,rate=rate,seed=seed,agree=len({d["state"] for d in L.values()})==1,sum_ok=len({d["bal_sum"] for d in L.values()})==1,cpu_ms_tx=1e3*np.mean([d["cpu"] for d in L.values()])/max(1,x.cert.notna().sum()))
        if keep: x.to_csv(keep,index=False)
        return r,x
    finally: c.stop()
# Assumed one-way delays (ms) between seven regions, chosen as round illustrative values, not measured by us.
REG=["US-East","US-West","Europe","S.America","Japan","SE Asia","S.Africa"]
G=np.array([[0,32,42,58,75,108,115],[32,0,68,88,52,85,142],[42,68,0,95,110,80,78],[58,88,95,0,130,160,170],[75,52,110,130,0,35,180],[108,85,80,160,35,0,160],[115,142,78,170,180,160,0]],float)
def main(which,out):
    R=[]
    def add(*a,**k): r,x=one(*a,**k); R.append(r); pd.DataFrame(R).to_csv(out,index=False); return r,x
    if which=="delay":
        for s,d,p in itertools.product((1,2,3),(0,10,25,50,100),("stream","block")): r,_=add("delay",7,p,200,uni(7,d),[d]*7,s); R[-1]["d"]=d
    if which=="size":
        for s,n,p in itertools.product((1,2,3),(4,7,10,13,16),("stream","block")): add("size",n,p,50,uni(n,25),[25]*n,s)
    if which=="geo":
        for reg,s,p in itertools.product(range(7),(1,2),("stream","block")): r,_=add("geo",7,p,200,G.tolist(),(G[reg]+1).tolist(),s); R[-1]["region"]=REG[reg]
    if which=="sat":
        for n,rs in ((4,(1000,2500,5000,7500,10000,15000,20000,25000)),(7,(500,1000,2500,5000,7500,10000)),(10,(250,500,1000,2500,5000))):
            for pr in ("stream","block"):
                for rt in rs:
                    try: r,_=add("sat",n,pr,rt,None,None,1,dur=8.0)
                    except Exception as e: print("stopped",n,pr,rt,repr(e)[:90]); break
                    if r["cert_p50"]>2000 or r["cert_tps"]<.8*r["offered"]: break
    if which=="sat2":
        for s in (2,3):
            for n,rs in ((4,(5000,7500,10000,15000,20000)),(7,(1000,2500,5000,7500)),(10,(250,500,1000,2500))):
                for pr in ("stream","block"):
                    for rt in rs:
                        try: r,_=add("sat",n,pr,rt,None,None,s,dur=8.0)
                        except Exception as e: print("stopped",n,pr,rt,repr(e)[:90]); break
    if which=="crash":
        for s,p in itertools.product((1,2,3,4,5),("stream","block")):
            r,x=add("crash",7,p,200,uni(7,25),[25]*7,s,dur=12.0,events=[(5.4,0)],keep=f"crash_{p}_{s}.csv"); w=x[(x.sched>=2)]; l=w.cert-w.sched; R[-1].update(max_ms=1e3*l.max(),over500=(l>.5).sum()+l.isna().sum(),lost=l.isna().sum(),maxgap_ms=1e3*np.diff(np.sort(w.cert.dropna())).max())
    pd.DataFrame(R).to_csv(out,index=False)
main(sys.argv[1],sys.argv[2])
