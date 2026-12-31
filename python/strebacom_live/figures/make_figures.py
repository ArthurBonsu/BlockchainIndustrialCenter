"""Draws the result figures of the paper from ../results. Plain matplotlib version of the original plotting code; layout may differ slightly."""
import os
from pathlib import Path
import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
plt.rcParams.update({"font.size":8,"axes.titlesize":9,"axes.labelsize":9,"legend.fontsize":8,"xtick.labelsize":7,"ytick.labelsize":7,"axes.spines.top":False,"axes.spines.right":False,"legend.frameon":False,"savefig.dpi":400,"axes.titlelocation":"left"})
HERE=Path(__file__).resolve().parent; R=str(HERE.parent/"results")+"/"; os.chdir(HERE)
BL=BLUE="#2B6CB0"; OR=ORG="#C2410C"; GR="#6B6B6B"
def panel_letter(ax,l,dx=-.12): ax.text(dx,1.02,l,transform=ax.transAxes,fontweight="bold",fontsize=10)

# --- live experiments
D={k:pd.read_csv(R+f"perf_{k}.csv") for k in ("delay","size","geo","crash","sat","sat2")}
sat=pd.concat([D["sat"],D["sat2"]],ignore_index=True)
print(all(d.agree.all() and d.sum_ok.all() for d in D.values()), sum(len(d) for d in D.values()))
dl=D["delay"].groupby(["d","proto"])[["prov_p50","cert_p50","cert_p99","ckpt_p50","done"]].mean(); print(dl.round(2).to_string())
sz=D["size"].groupby(["n","proto"])[["cert_p50","cert_p99","done"]].median(); print(sz.round(1).to_string())
ge=D["geo"].groupby(["region","proto"],sort=False)[["prov_p50","cert_p50","ckpt_p50"]].mean(); g=ge.cert_p50.unstack(); g["red"]=100*(1-g.stream/g.block); print(g.round(1).to_string())
cr=D["crash"].groupby("proto")[["max_ms","over500","lost","maxgap_ms"]].agg(["min","max"]); print(cr.round(1).to_string())
ld=sat.groupby(["n","rate","proto"])[["cert_tps","cert_p50","cert_p95","done"]].median(); print(ld.round(1).to_string())
# --- latency of the three systems
HS="#6B4C9A"; sty={"hotstuff":(HS,"^","HotStuff"),"block":(OR,"s","Block protocol"),"stream":(BL,"o","Strebacom")}
A={k:pd.concat([D[k],pd.read_csv(R+f"hotstuff_{k}.csv")],ignore_index=True) for k in ("delay","size","geo")}
fig,ax=plt.subplots(1,3,figsize=(6.95,2.85),layout="constrained",gridspec_kw=dict(width_ratios=[1,1,1.35]))
d3=A["delay"].groupby(["proto","d"]).cert_p50.mean(); x=[0,10,25,50,100]; a=ax[0]
for p,(c,k,l) in sty.items(): a.plot(x,[d3[p,d] for d in x],color=c,marker=k,ms=4,lw=1.5,label=l,zorder=3)
xx=np.array([0,100])
for f in (3,5): a.plot(xx,f*xx,"--",color=GR,lw=.8,zorder=1)
a.set(xlabel="One-way link delay $\\delta$ (ms)",ylabel="Median latency (ms)",ylim=(-25,1000),xlim=(-4,106)); a.set_xticks([0,25,50,75,100])
a=ax[1]
for (p,(c,k,l)),o in zip(sty.items(),(0,.2,-.2)):
    q=A["size"][A["size"].proto==p].groupby("n"); md=q.cert_p50.median(); hi=q.cert_p99.max(); a.errorbar(md.index+o,md,yerr=[0*md,hi-md],color=c,marker=k,ms=4,lw=1.5,capsize=2,elinewidth=.9)
a.set(xlabel="Validators",ylim=(0,345)); a.set_xticks([4,7,10,13,16])
a=ax[2]; g3=A["geo"].groupby(["region","proto"]).cert_p50.mean().unstack(); o=["US-East","US-West","Europe","S.America","Japan","SE Asia","S.Africa"]; yy=np.arange(7)[::-1]
for p,off,ht in (("stream",.27,None),("block",0,"///"),("hotstuff",-.27,"...")): a.barh(yy+off,g3.loc[o,p],.25,color=sty[p][0],hatch=ht,ec="white",lw=0)
a.set_yticks(yy,o); a.tick_params(axis="y",length=0); a.set(xlabel="Median latency (ms), client region",xlim=(0,850))
for a,l in zip(ax,"abc"): panel_letter(a,l)
h,l=ax[0].get_legend_handles_labels(); fig.legend(h[::-1],l[::-1],loc="outside upper center",ncols=3)
fig.savefig("fig_live_latency.png"); plt.close(fig)
# --- crash of validator 0
fig,ax=plt.subplots(3,1,figsize=(3.4,3.5),sharex=True,layout="constrained")
for a,p,kt in zip(ax,("stream","block","hotstuff"),(5.0,5.0,5.4)):
    d=pd.read_csv(f"{R}crash_traces/crash_{p}_1.csv"); a.plot(d.sched,(d.cert-d.sched)*1e3,".",ms=1.8 if p!="hotstuff" else 3,color=sty[p][0]); a.set_title(sty[p][2]); a.set_ylim(-60,3700); a.set_yticks([0,1000,2000,3000]); a.axvline(kt,color=GR,ls="--",lw=.9)
ax[0].text(5.2,2700,"validator 0 crashes",fontsize=7,color="#555555"); ax[2].set_xlabel("Send time (s)"); fig.supylabel("Latency (ms)",fontsize=9)
fig.savefig("fig_live_crash.png"); plt.close(fig)
# --- seven cloud regions
c=pd.read_csv(R+"cloud_summary.csv"); m=c[c.file.str.contains("client")].copy(); m[["p","r","s"]]=m.file.str.extract(r"(\w+?)_client(\d)_seed(\d)"); m["r"]=m.r.astype(int)
N=["US-East","US-West","Belgium","São Paulo","Tokyo","Singapore","Johannesburg"]; gc=m.groupby(["r","p"])[["prov50","cert50","ckpt50"]].mean(); y=np.arange(7)[::-1]
fig,ax=plt.subplots(1,2,figsize=(6.95,2.45),layout="constrained",gridspec_kw=dict(width_ratios=[1.3,1])); a,b=ax
for p,co,o,l in (("stream",BL,.2,"Strebacom"),("block",OR,-.2,"Block protocol")):
    a.barh(y+o,[gc.loc[(i,p),"cert50"] for i in range(7)],.36,color=co,label=l,zorder=2,hatch=None if p=="stream" else "///",ec="white",lw=0)
    for i in range(7): a.plot(np.sort(m[(m.r==i)&(m.p==p)].cert50.values),y[i]+o+np.array([-.09,0,.09]),"o",ms=2.4,mfc="white",mec="black",mew=.5,zorder=4)
for i in range(7): a.text(638,y[i],f"−{100*(1-gc.loc[(i,'stream'),'cert50']/gc.loc[(i,'block'),'cert50']):.0f}%",ha="right",va="center")
a.set_yticks(y,N); a.set(xlabel="Median certification latency (ms)",xlim=(0,640)); a.legend(loc="lower center",bbox_to_anchor=(.45,1),ncols=2)
for k,co,mk,l in (("prov50",GR,"^","Provisional"),("cert50",BL,"o","Certified"),("ckpt50","#0F766E","s","Checkpointed")): b.plot([gc.loc[(i,"stream"),k] for i in range(7)],y,mk,color=co,ms=5,label=l)
b.set_yticks(y,[]); b.set(xlabel="Median time to each tier (ms)",xlim=(0,900),ylim=a.get_ylim()); b.legend(loc="lower center",bbox_to_anchor=(.5,1),ncols=3,handletextpad=.1,columnspacing=.7)
fig.savefig("fig_cloud.png"); plt.close(fig)
# --- load
fig,ax=plt.subplots(1,3,figsize=(7.0,2.3),sharey=True,layout="constrained")
for a,n in zip(ax,(4,7,10)):
    for p,c,m,l in (("stream",BL,"o","Strebacom"),("block",OR,"s","Block protocol")):
        q=ld.xs((n,p),level=("n","proto")); a.plot(q.cert_tps,q.cert_p95,color=c,marker=m,ms=4,lw=1.4,ls="-" if p=="stream" else "--",label=l)
    a.set_yscale("log"); a.set_yticks([5,10,30,100,300,1000],["5","10","30","100","300","1k"]); a.minorticks_off(); a.set_title(f"{n} validators"); a.set_xlabel("Certified payments/s"); a.xaxis.set_major_formatter(lambda v,_: f"{v/1000:g}k" if v else "0"); a.margins(.06)
ax[0].set_ylabel("95th percentile latency (ms)"); h,l=ax[0].get_legend_handles_labels(); fig.legend(h,l,loc="outside upper center",ncols=2)
fig.savefig("fig_live_load.png"); plt.close(fig)

# --- emulated mode study

res=pd.read_csv(R+"mode_study_summary.csv")
st=res[(res.pattern=="steady")&(res.rho>0)]
fig,axs=plt.subplots(1,3,figsize=(7.0,3.2),layout="constrained")
cols={"static-fast":"#7A7A7A","static-certified":"#2B6CB0","adaptive":"#C2410C"}
mk={"static-fast":"s","static-certified":"^","adaptive":"o"}
# Methods: Emulated 31-validator stream (7 Byzantine, quorum 21), 200 paired seeds x 30 s per attack rate.
# 1. Cost = mean honest-transaction decision time + penalty x reversals per honest transaction.
# 2. Static-fast releases at f+1 votes; static-certified waits for 2f+1; adaptive switches on evidence of conflicts.
# 3. Bars are 95% intervals over seeds; vote latencies are assumed lognormal (median 60 ms).
for ax,P in zip(axs,[250,1000,4000]):
    g=st[st.P==P]
    for k in cols:
        ax.errorbar(g.rho,g["cost_"+k],yerr=g["ci_"+k],color=cols[k],marker=mk[k],ms=3.5,lw=1.2,capsize=2,label=k)
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xticks([0.01,0.1,0.5]); ax.set_xticklabels(["1%","10%","50%"]); ax.minorticks_off()
    ax.set_yticks([60,100,300,1000,3000]); ax.set_yticklabels(["60","100","300","1k","3k"])
    ax.set_title(f"Reversal penalty {P} ms")
    ax.set_xlabel("Attacked share of transactions")
axs[0].set_ylabel("Cost per honest transaction (ms)")
h,l=axs[0].get_legend_handles_labels()
fig.legend(h,l,loc="outside upper center",ncols=3)
fig.savefig("fig_mode_study.png")
plt.close(fig)

# --- quorum bands
# Methods: n = 31 validators. For each quorum q, status of b Byzantine validators from the band theorem:
# safe and live if b <= n-q; stall without fork if n-q < b < 2q-n; fork possible if b >= 2q-n.
n=31; qs=[21,24,25,28]
fig,ax=plt.subplots(figsize=(3.5,2.7),layout="constrained")
for i,q in enumerate(qs):
    a=n-q; f_=2*q-n
    ax.barh(i,a+0.5,left=-0.5,color=BLUE,ec="white")
    if f_-a-1>0: ax.barh(i,f_-a-1,left=a+0.5,color="#E0B040",ec="white",hatch="//")
    ax.barh(i,n+0.5-(f_-0.5),left=f_-0.5,color=ORG,ec="white",hatch="xx")
ax.set_yticks(range(len(qs))); ax.set_yticklabels([f"$q={q}$" for q in qs]); ax.invert_yaxis()
ax.set_xlim(-0.5,31); ax.set_xlabel("Byzantine validators $b$ (of $n=31$)")
fig.legend(handles=[Patch(fc=BLUE,label="safe, live"),Patch(fc="#E0B040",hatch="//",label="stall, no fork"),Patch(fc=ORG,hatch="xx",label="fork")],loc="outside upper center",ncols=3)
fig.savefig("fig_quorum_bands.png")
plt.close(fig)

