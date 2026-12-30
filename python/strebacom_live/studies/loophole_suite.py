"""Order-dependence of the rolling hash (L5), Kuramoto attack (L4) and checks of the earlier design (L1-L3). Writes loophole_suite_results.md."""
import numpy as np, pandas as pd, math, hashlib, random
rng = np.random.default_rng(7)
out = {}

# ---- L1: can the published 70/85/95 confidence tiers be both safe and reachable?  C = 1-exp(-lam*s), s = weighted support fraction in [0,1]
tiers = {"provisional":0.70,"economic":0.85,"absolute":0.95}
rows=[]
for lam in [1.0,2.0,3.0,4.47,8.0]:
    for t,c in tiers.items():
        s = -math.log(1-c)/lam
        rows.append(dict(lam=lam,tier=t,support_needed=round(s,3),reachable=s<=1.0,
                         safe_beta0=s>0.5, safe_beta20=s>0.6, safe_beta33=s>2/3))
L1 = pd.DataFrame(rows); out["L1"]=L1
print("L1: support fraction needed per tier; 'safe' requires support > (1+beta)/2\n", L1.to_string(index=False))
lams = np.linspace(0.5,10,2000)
both = [l for l in lams if all((-math.log(1-c)/l)>0.5 and (-math.log(1-c)/l)<=1 for c in tiers.values())]
print("lambda values making ALL THREE tiers safe at beta=0 and reachable:", "none" if not both else (min(both),max(both)))
prov_safe = [l for l in lams if 0.5 < -math.log(1-0.70)/l <= 1]
print("lambda range making provisional tier safe at beta=0:", (round(min(prov_safe),2),round(max(prov_safe),2)))
print("lambda needed for absolute tier reachable (s<=1):", round(-math.log(0.05),3), "or higher")

# ---- L2: fraud-proof detection delay (2*Delta, paper Sec II-B) vs earliest tier latency (paper Sec IV-G)
tier_min = {"provisional":100,"economic":200,"absolute":350}
rows=[]
for D in [25,50,100,150,200,300]:
    r={"Delta_ms":D,"detection_ms":2*D}
    for t,L in tier_min.items(): r[t+"_final_before_detection"]= L < 2*D
    rows.append(r)
L2=pd.DataFrame(rows); out["L2"]=L2
print("\nL2: tier can finalize before an equivocation can be detected\n", L2.to_string(index=False))

# ---- L3: confidence formula in the repo (strebacom_cloud_config.calculate_distributed_consensus): negative votes add 0, confidence grows with time
def conf_dist(votes, elapsed_s, lam_base=8.0, peers=10, tsf=10.0):
    te = max(elapsed_s,0.001)*tsf
    vw=0.0; ts=0.0
    for v,c in votes:
        wi = rng.uniform(1,3); vi = 1.0 if v else 0.0; ri = c
        vw += wi*vi*ri*math.log(1+te)*0.8; ts += wi
    vw = (vw/ts)*len(votes)
    lam = lam_base*(1+0.5*len(votes)/peers)*1.3
    return min(1-math.exp(-lam*vw*te),0.999)
rows=[]
for label,votes in [("1 Byzantine supports (conf 0.3), 9 honest reject",[(True,0.3)]+[(False,0.95)]*9),
                    ("0 supporters, 10 honest reject",[(False,0.95)]*10),
                    ("10 honest support (conf 0.9)",[(True,0.9)]*10)]:
    for el in [0.01,0.05,0.1,0.2,0.5,1.0]:
        cs=[conf_dist(votes,el) for _ in range(300)]
        rows.append(dict(scenario=label,elapsed_s=el,mean_confidence=round(float(np.mean(cs)),4)))
L3=pd.DataFrame(rows); out["L3"]=L3
print("\nL3: repo confidence vs elapsed time\n", L3.pivot(index="scenario",columns="elapsed_s",values="mean_confidence").to_string())

# ---- L4: Kuramoto sync with Byzantine 'zealot' oscillators (K=2, paper Sec IV-D). Zealots broadcast honest-circular-mean + offset
def kuramoto(N=10,b=0,K=2.0,T=60,dt=0.01,offset=math.pi/2,seed=0):
    r=np.random.default_rng(seed)
    h=N-b; w=1+r.uniform(-0.05,0.05,h); th=r.uniform(0,2*np.pi,h)
    th0=th.copy()
    for _ in range(int(T/dt)):
        mean = np.angle(np.exp(1j*th).mean())
        zphase = mean+offset          # adversary tracks the honest mean and pushes ahead
        pull = (np.sin(th[None,:]-th[:,None]).sum(1) + b*np.sin(zphase-th))
        th = th + dt*(w + K/N*pull)
    # honest spread: max circular distance from circular mean
    dev = np.abs(np.angle(np.exp(1j*(th-np.angle(np.exp(1j*th).mean())))))
    # average honest angular speed over the run is approximated by winding of mean (recompute quickly)
    return dev.max(), w.mean()
rows=[]
for b in [0,1,2,3,4]:
    spreads=[kuramoto(b=b,seed=s)[0] for s in range(10)]
    rows.append(dict(byzantine_of_10=b,max_honest_dev_rad=round(float(np.mean(spreads)),3),
                     as_fraction_of_cycle=round(float(np.mean(spreads))/(2*math.pi),3)))
L4=pd.DataFrame(rows); out["L4"]=L4
print("\nL4: honest phase deviation under Byzantine zealots (offset=pi/2)\n", L4.to_string(index=False))
print("L4 note: phases are circular, so 'Ta precedes Tb if phi_a < phi_b' is undefined across the 0/2pi wrap")

# ---- L5: rolling hash H' = Hash(H||T||root) is order-dependent; stream has no total order
def final_hash(order):
    H="genesis"
    for t in order: H=hashlib.sha256(f"{H}|{t}".encode()).hexdigest()
    return H
rows=[]
txs=list(range(100)); V=20
for p in [0.0,0.001,0.01,0.1,1.0]:
    hashes=[]
    for v in range(V):
        o=txs.copy()
        if p>=1.0: random.Random(v).shuffle(o)
        else:
            rr=random.Random(v)
            for i in range(len(o)-1):
                if rr.random()<p: o[i],o[i+1]=o[i+1],o[i]
        hashes.append(final_hash(o))
    rows.append(dict(adjacent_swap_prob=p,distinct_hashes_of_20=len(set(hashes))))
L5=pd.DataFrame(rows); out["L5"]=L5
print("\nL5: rolling hash agreement among 20 honest validators receiving the same 100 txs\n", L5.to_string(index=False))

with open("loophole_suite_results.md","w") as f:
    for k,v in out.items(): f.write(f"## {k}\n\n"+v.to_markdown(index=False)+"\n\n")
