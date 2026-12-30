"""Exact fork and stall bands, n=31. Writes safety_band_table.csv."""
import numpy as np, pandas as pd, math, json, time
t0=time.time()

# ================= PRE-REGISTERED PASS RULES (fixed before any run) =================
PASS_RULES = {
 "P1_safety": "Across every run and every attacked transaction, no two conflicting certificates exist (certificate = >= q signed votes).",
 "P2_adaptive_vs_best_static": "At every steady attack rate and every penalty P in {250,1000,4000} ms, adaptive cost <= 1.10 x min(static-fast, static-certified) cost (paired means).",
 "P3_adaptive_wins_somewhere": "There is at least one (rate, P) cell where adaptive cost is lower than both statics with a 95% paired CI that excludes zero.",
 "P4_mode_changes_bounded": "Mean mode changes per run <= 2*ceil(T/H)+2 (H = hold) under pulse attack.",
 "P5_accountability": "In every enumerated fork case, the intersection of the two certificate signer sets has >= 2q-n members, all Byzantine.",
}
print(json.dumps(PASS_RULES,indent=1))

# ================= Part A: exact safety/liveness bands (n=31) =================
n=31; f=(n-1)//3
rows=[]
for theta in [2/3,0.75,0.80,0.90]:
    q=math.ceil(theta*n - 1e-9)
    for b in range(0,16):
        h=n-b
        fork = (h//2 + b) >= q          # best adversarial split of honest voters; Byzantine sign both
        live = (n-b) >= q               # honest tx still certifies when Byzantine stay silent
        inter = 2*q-n
        # accountability check in fork case: explicit signer sets
        acc_ok=None
        if fork:
            h1=h-h//2; h2=h//2
            # T1 signers: h1 honest + b byz ; need >= q -> choose exactly q signers incl. all byz
            s1=set(range(b))|set(range(b,b+min(h1,q-b)))
            s2=set(range(b))|set(range(b+h1,b+h1+min(h2,q-b)))
            common=s1&s2
            acc_ok = (len(common)>=2*q-n) and all(x<b for x in common)
        rows.append(dict(theta=round(theta,3),q=q,b=b,beta=round(b/n,3),fork=fork,live=live,
                         status=("FORK" if fork else ("safe+live" if live else "STALL (no fork)")),
                         min_intersection=inter,accountable=acc_ok))
band=pd.DataFrame(rows); band.to_csv("safety_band_table.csv",index=False)
for th,g in band.groupby("theta"):
    q=g.q.iloc[0]
    sl=g[g.status=="safe+live"].b.max(); 
    st=g[g.status=="STALL (no fork)"].b; fk=g[g.status=="FORK"].b
    print(f"theta={th} q={q}: safe+live for b<= {sl} (beta<={sl/n:.3f}); stall-only b in [{st.min() if len(st) else None},{st.max() if len(st) else None}]; first fork b={fk.min() if len(fk) else None} (beta={fk.min()/n if len(fk) else float('nan'):.3f})")
print("P5 accountability all true:", band[band.fork].accountable.all(), " fork cases:",int(band.fork.sum()))
print("n=31,f=10,q=21 -> min intersection 2q-n =",2*21-31)
