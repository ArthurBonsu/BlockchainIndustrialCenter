"""Emulated adaptive-mode study. Writes mode_study_summary.csv. The pass rules are in quorum_bands.py."""
import numpy as np, pandas as pd, math, json
n=31; f=10; q=21; b=7                  # b Byzantine (< n/3), honest h=24
h=n-b
MED=60.0; SIG=0.5                       # per-vote one-way+verify latency, lognormal median ms (ASSUMED, not measured)
D=100.0; G=60.0                         # adversary delay of conflicting votes to observer (ms); gossip to see conflict (ms)
CK=100.0                                # checkpoint interval ms; mode takes effect 2 checkpoints after decision
LAM=200.0                               # tx/s
T=30000.0                               # run length ms
W=1000.0; RHI=0.03; RLO=0.01; H=2000.0  # governor window, thresholds, hold
PEN=[250,1000,4000]
rng_master=np.random.SeedSequence(2026)

def one_run(rng, rho_fn):
    N=rng.poisson(LAM*T/1000.0)
    t=np.sort(rng.uniform(0,T,N))
    att = rng.random(N) < rho_fn(t)
    lat=rng.lognormal(math.log(MED),SIG,(N,h))          # honest vote latencies
    lat.sort(axis=1)
    fast_h = lat[:,f]                                    # (f+1)th honest vote (Byzantine silent: worst case)
    cert_h = lat[:,q-1]                                  # (2f+1)th honest vote
    # attacked tx: T1 voters = 12 honest + 7 Byzantine voting fast (20ms); observer blind to conflict for D ms
    la=rng.lognormal(math.log(MED),SIG,(N,h//2)); la.sort(axis=1)
    allv=np.concatenate([np.full((N,b),20.0),la],axis=1); allv.sort(axis=1)
    rel_t=allv[:,f]                                      # time of (f+1)th T1 vote
    release = att & (rel_t < D)                          # provisional released before conflict visible
    # P1 check: votes for each side = h//2 + b < q  -> no certificate possible
    assert (h//2 + b) < q
    # evidence availability time (committed at next checkpoint + one more)
    ev_t = np.where(att, np.ceil((t+D+G)/CK)*CK + CK, np.inf)
    # governor over checkpoints
    ncp=int(T/CK)+3
    mode_at=np.zeros(ncp,dtype=int)                      # 0 fast, 1 certified (mode in effect for arrivals in checkpoint slot)
    decided=np.zeros(ncp,dtype=int); last_change=-1e9; cur=0; changes=0
    idx_t=t; 
    for k in range(ncp):
        c=k*CK
        lo=c-W-(D+G+2*CK); hi=c-(D+G+2*CK)
        m=(idx_t>lo)&(idx_t<=hi)
        cnt=m.sum()
        if cnt>=5:
            ev=((ev_t<=c)&m).sum(); rh=ev/cnt
        else: rh=0.0
        new=cur
        if cur==0 and rh>RHI: new=1
        elif cur==1 and rh<RLO and (c-last_change)>=H: new=0
        if new!=cur: changes+=1; last_change=c; cur=new
        decided[k]=cur
    eff=np.zeros(ncp,dtype=int); 
    for k in range(ncp): eff[k]=decided[max(k-2,0)]
    slot=np.minimum((t/CK).astype(int),ncp-1)
    mode=eff[slot]
    honest=~att
    out={}
    for name,m_ in [("static-fast",np.zeros(N,int)),("static-certified",np.ones(N,int)),("adaptive",mode)]:
        lat_h=np.where(m_==0,fast_h,cert_h)[honest].mean()
        rev=((m_==0)&release).sum()/max(honest.sum(),1)
        out[name]=(lat_h,rev)
    return out,changes,att.mean()

def rho_steady(r): return lambda t: np.full_like(t,r)
def rho_pulse(avg,on=2000.0,per=10000.0):
    duty=on/per; ron=min(1.0,avg/duty)
    return lambda t: np.where((t%per)<on,ron,0.0)

SEEDS=200
cells=[("steady",r) for r in [0,0.005,0.01,0.02,0.05,0.1,0.25,0.5]]+[("pulse",r) for r in [0.02,0.05,0.1]]
recs=[]
for (pat,r) in cells:
    fn=rho_steady(r) if pat=="steady" else rho_pulse(r)
    ss=rng_master.spawn(SEEDS)
    per=[]
    for s in ss:
        o,ch,am=one_run(np.random.default_rng(s),fn); per.append((o,ch))
    for P in PEN:
        cost={k:np.array([p[0][k][0]+P*p[0][k][1] for p in per]) for k in ["static-fast","static-certified","adaptive"]}
        best=np.minimum(cost["static-fast"],cost["static-certified"])
        d=cost["adaptive"]-best
        ci=lambda x:(x.mean(),1.96*x.std(ddof=1)/math.sqrt(len(x)))
        row=dict(pattern=pat,rho=r,P=P,changes=np.mean([p[1] for p in per]),
                 lat_fast=np.mean([p[0]["static-fast"][0] for p in per]),lat_cert=np.mean([p[0]["static-certified"][0] for p in per]),
                 rev_fast=np.mean([p[0]["static-fast"][1] for p in per]),rev_adapt=np.mean([p[0]["adaptive"][1] for p in per]),
                 lat_adapt=np.mean([p[0]["adaptive"][0] for p in per]))
        for k in cost: row["cost_"+k],row["ci_"+k]=ci(cost[k])
        row["adapt_minus_best"],row["ci_adapt_minus_best"]=ci(d)
        dm=cost["adaptive"]-np.maximum(0,0)  # placeholder
        # paired vs each static for P3
        row["adapt_lt_both_sig"]=bool(ci(cost["adaptive"]-cost["static-fast"])[0]+ci(cost["adaptive"]-cost["static-fast"])[1]<0 and ci(cost["adaptive"]-cost["static-certified"])[0]+ci(cost["adaptive"]-cost["static-certified"])[1]<0)
        recs.append(row)
res=pd.DataFrame(recs); res.to_csv("mode_study_summary.csv",index=False)
pd.set_option("display.width",250); pd.set_option("display.max_columns",30)
print(res[["pattern","rho","P","changes","lat_fast","lat_cert","rev_fast","rev_adapt","cost_static-fast","cost_static-certified","cost_adaptive","adapt_minus_best","ci_adapt_minus_best","adapt_lt_both_sig"]].round(3).to_string())
st=res[res.pattern=="steady"]
p2=((st.cost_adaptive<=1.10*np.minimum(st["cost_static-fast"],st["cost_static-certified"]))).all()
print("P1 safety: assert held in all runs (no certificate possible: h//2+b =",h//2+b,"< q =",q,")")
print("P2 adaptive<=1.10*best static in ALL steady cells:",bool(p2)); print(st.loc[~(st.cost_adaptive<=1.10*np.minimum(st["cost_static-fast"],st["cost_static-certified"])),["rho","P","cost_static-fast","cost_static-certified","cost_adaptive"]].round(2).to_string())
print("P3 any cell adaptive < both (CI):",bool(res.adapt_lt_both_sig.any()), res[res.adapt_lt_both_sig][["pattern","rho","P"]].values.tolist())
pl=res[res.pattern=="pulse"]; print("P4 mean changes pulse:",pl.changes.round(2).tolist()," bound:",2*math.ceil(T/H)+2)
