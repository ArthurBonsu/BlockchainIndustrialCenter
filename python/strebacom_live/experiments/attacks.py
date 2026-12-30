"""Pass/fail checks on a live 7-validator cluster. Expected outcomes are fixed here, before any run."""
from lab import *
R=[]
def chk(rep,grp,name,exp,ok,obs): R.append(dict(rep=rep,group=grp,check=name,expected=exp,passed=bool(ok),observed=str(obs)[:160]))
K=lambda s,q: str((s<<32)|q)
hx=lambda t: th(t)[:8].hex()
def wait(f,to=6,dt=.05):
    t=time.time()
    while time.time()-t<to:
        if f(): return True
        time.sleep(dt)
    return bool(f())
def send(c,t,ids=None):
    for i in (range(c.n) if ids is None else ids): c.c[i].send(TX,t)
def applied(c,k,ids): return [c.dump(i)["applied"].get(k) for i in ids]
def allhave(c,t,ids=None,to=8):
    ids=range(c.n) if ids is None else ids; k=str(struct.unpack("<I",t[:4])[0]<<32|struct.unpack("<I",t[4:8])[0]); return wait(lambda: all(a==hx(t) for a in applied(c,k,ids)),to)
def same(D): return len({d["state"] for d in D.values()})==1
def pre(L): 
    m=min(map(len,L)); return all(l[:m]==L[0][:m] for l in L)
def tiers(c,t): return sorted({r[3] for x in c.c for r in x.rep if r[2]==hx(t)})
def mk(**k): return Cluster(7,accts=100,bal=1000,**k)
def run(rep):
    A=lambda *a: chk(rep,*a)
    # --- forged and malformed messages
    c=mk(); ids=range(7)
    try:
        neg=[]; g=tx(0,0,1,5)
        neg.append(("Random client signature",g[:20]+os.urandom(64)))
        neg.append(("Signed with another account's key",tx(1,0,2,5,signer=3)))
        t=tx(2,0,3,5); neg.append(("Amount changed after signing",t[:12]+struct.pack("<Q",500)+t[20:]))
        t=tx(3,0,4,5); neg.append(("Recipient changed after signing",t[:8]+struct.pack("<I",9)+t[12:]))
        neg.append(("Signature lifted from another payment",tx(4,0,5,5)[:20]+tx(4,1,5,5)[20:]))
        t=tx(5,0,6,5); S=int.from_bytes(t[52:],"little")+2**252+27742317777372353535851937790883648493; neg.append(("Malleated signature (S+L)",t[:52]+S.to_bytes(32,"little")))
        neg.append(("Payment above balance",tx(6,0,7,1001))); neg.append(("Zero amount",tx(7,0,8,0))); neg.append(("Unknown recipient",tx(8,0,5000,1)))
        for _,t in neg: send(c,t)
        time.sleep(1.2); D=c.dumps()
        for i,(nm,_) in enumerate(neg): A("Forged payments",nm,"never certified",all(K(i,0) not in d["applied"] for d in D.values()),[d["applied"].get(K(i,0)) for d in D.values()])
        t=tx(10,0,11,100); send(c,t); allhave(c,t)
        for _ in range(20): send(c,t)
        time.sleep(.6); D=c.dumps(); A("Forged payments","Certified payment replayed 20 times","debited once",all(d["bal"][10]==900 and d["bal"][11]==1100 for d in D.values()),D[0]["bal"][10:12])
        a,b=tx(12,0,13,1),tx(12,1,13,1); send(c,b); time.sleep(.6); held=all(x is None for x in applied(c,K(12,1),ids)); send(c,a); ok=allhave(c,b); A("Forged payments","Sequence gap","held until the gap is filled",held and ok,(held,ok))
        for s in range(5): send(c,tx(14,s,15,400))
        time.sleep(1); D=c.dumps(); A("Forged payments","Overdraft race, 5 x 400 from 1000","exactly 2 certified, no negative balance",all(sum(K(14,s) in d["applied"] for s in range(5))==2 and d["bal_min"]>=0 for d in D.values()),D[0]["bal"][14])
        for x in c.c:
            for t in range(1,24):
                if t not in (DUMP,CTRL,HELLO): x.send(t,os.urandom(37)); x.send(t,b"")
        t=tx(16,0,17,1); send(c,t); A("Forged payments","Random bytes on every message type","validators keep certifying",allhave(c,t),"alive")
        # votes. The payment used has a sequence gap, so honest validators never vote for it.
        v=tx(20,5,21,1); k=(20<<32)|5; h=th(v); send(c,v); push=lambda f:[x.send(FRAME,f) for x in c.c]; gone=lambda: (time.sleep(.5),all(x is None for x in applied(c,str(k),ids)))[1]
        for i in range(5): f=vframe(i,[(k,h)]); push(f[:-64]+os.urandom(64))
        A("Forged votes","Random vote signatures from 5 names","not certified",gone(),"")
        for i in range(5): push(vframe(i,[(k,h)],signer=0))
        A("Forged votes","One validator signs under 5 names","not certified",gone(),"")
        for i in range(5): f=vframe(i,[(k,os.urandom(32))]); push(f[:14]+h+f[46:])
        A("Forged votes","Vote target swapped after signing","not certified",gone(),"")
        for i in range(7,12): push(vframe(i,[(k,h)]))
        A("Forged votes","Votes from non-members","not certified",gone(),"")
        for _ in range(10): push(vframe(0,[(k,h)])); push(vframe(1,[(k,h)]*5))
        A("Forged votes","2 validators repeat votes 60 times","counted twice, not certified",gone(),"")
        push(vframe(2,[(k,h)])); push(vframe(3,[(k,h)])); lo=gone(); push(vframe(4,[(k,h)])); hi=allhave(c,v); A("Forged votes","Quorum boundary: 4 votes, then the 5th","4 rejected, 5 accepted",lo and hi,(lo,hi))
        # evidence framing and checkpoints
        m0=[d["modes"][-1] for d in c.dumps().values()]
        def ev(k,x,y): return struct.pack("<IQ",len(x),k)+x+y
        x,y=vframe(6,[(7,b"a"*32)]),vframe(6,[(7,b"b"*32)]); bad=[ev(7,x,y[:-64]+os.urandom(64)),ev(7,x,x),ev(7,x,vframe(5,[(7,b"b"*32)])),ev(7,x,vframe(6,[(8,b"b"*32)]))]
        for nm,e in zip(("Forged second vote","Same vote shown twice","Votes from two different validators","Votes on two different payments"),bad):
            [z.send(EVV,e) for z in c.c]; time.sleep(.3); D=c.dumps(); A("Framing",nm,"nobody accused, mode unchanged",all(not d["culprits"] and d["modes"][-1]==0 for d in D.values()),D[0]["culprits"])
        a,b=tx(30,0,31,1),tx(30,0,32,1); [z.send(EVT,a+b[:20]+os.urandom(64)) for z in c.c]; time.sleep(.3); D=c.dumps(); A("Framing","Forged client double spend","mode unchanged",all(d["modes"][-1]==0 for d in D.values()),D[0]["modes"][-3:])
        k0=D[0]["ck"]; 
        for kk in range(k0,k0+4):
            p=struct.pack("<QQII",kk,0,1,0)+os.urandom(32); [z.send(PROP,p+os.urandom(64)) for z in c.c]
            for i in range(7): [z.send(CKV,struct.pack("<HQ",i,kk)+os.urandom(128)) for z in c.c]
        t=tx(33,0,34,1); send(c,t); ok=wait(lambda: 3 in tiers(c,t)); D=c.dumps(); A("Checkpoint attacks","Forged proposals and checkpoint votes","ignored, next checkpoint completes",ok and pre([d["digs"] for d in D.values()]),(ok,k0,D[0]["ck"]))
        kk=D[0]["ck"]; w=0; p=struct.pack("<QQII",kk,w,1,0)+os.urandom(32); p+=key("val",(kk+w)%7).sign(sha(b"O",p)); [z.send(PROP,p) for z in c.c]; t=tx(35,0,36,1); send(c,t); ok=wait(lambda: 3 in tiers(c,t),12); D=c.dumps(); A("Checkpoint attacks","Byzantine leader proposes an uncertified payment","refused, later leader completes",ok and pre([d["digs"] for d in D.values()]),(ok,D[0]["ck"]))
        [c.ctrl(i,"byz badacc") for i in (0,1)]; t=tx(37,0,38,1); send(c,t); ok=wait(lambda: 3 in tiers(c,t),12); A("Checkpoint attacks","2 validators sign a wrong accumulator","checkpoint completes without them",ok,ok)
    finally: c.stop()
    # --- Byzantine validators and clients
    for nm,b in (("silent","silent"),("send invalid vote signatures","badsig")):
        c=mk()
        try:
            [c.ctrl(i,"byz "+b) for i in (0,1)]; T=[tx(s,0,50,1) for s in range(20)]; [send(c,t) for t in T]; ok=all(allhave(c,t,range(2,7)) for t in T); A("Byzantine validators",f"2 of 7 {nm}","all 20 payments certified",ok,ok)
        finally: c.stop()
    def split(q,byz,a_to,b_to,**k):
        c=mk(q=q,**k); [c.ctrl(i,"byz equiv") for i in byz]; time.sleep(.1); a,b=tx(1,0,2,700),tx(1,0,3,700); send(c,a,a_to); send(c,b,b_to); time.sleep(.05); send(c,a,byz); send(c,b,byz); return c,a,b  # Byzantine votes are withheld until every honest vote is cast
    for one in (True,False):
        c=mk()
        try:
            A_,B_=tx(60,0,61,1),tx(60,0,62,1); kk=60<<32; e1,e2=(kk,th(A_)),(kk,th(B_)); fr=[vframe(6,[e1,e2])] if one else [vframe(6,[e1]),vframe(6,[e2])]
            [z.send(FRAME,f) for f in fr for z in c.c]; ok=wait(lambda: all(d["culprits"]==[6] for d in c.dumps().values())); A("Byzantine validators","Both conflicting votes in one signed frame" if one else "Conflicting votes in two separate frames","validator 6 named, nobody else",ok,ok)
        finally: c.stop()
    c,a,b=split(5,(0,1),(2,3,4),(5,6),bench=0)
    try:
        H=range(2,7); ok=allhave(c,a,H); wait(lambda: all(d["culprits"]==[0,1] and max(d["modes"])>=2 for d in c.dumps().values())); D={i:c.dump(i) for i in H}
        A("Byzantine validators","2 of 7 vote for both sides of a double spend","one side certified, same on all honest",ok and not any(d["forks"] for d in D.values()) and same(D),[d["forks"] for d in D.values()])
        A("Byzantine validators","Attribution of the 2 equivocators","exactly validators 0 and 1 named",all(d["culprits"]==[0,1] for d in D.values()),[d["culprits"] for d in D.values()])
        up=[d["modes"].index(2) if 2 in d["modes"] else -1 for d in D.values()]; A("Security hedge","Proven equivocation","checkpointed mode at the same height everywhere",len(set(up))==1 and up[0]>0,up)
        cur=lambda: [d["modes"][d["ck"]] for d in c.dumps().values()]; w=wait(lambda: min(cur())==2,6,.02); t=tx(40,0,41,1); send(c,t); got=wait(lambda: 3 in tiers(c,t)); first=[r[3] for x in c.c for r in x.rep if r[2]==hx(t)]; A("Security hedge","Checkpointed mode","client told only at the checkpoint tier",w and got and set(first)=={3},(w,sorted(set(first))))
        dn=wait(lambda: max(cur())==0,20); D={i:c.dump(i) for i in H}; M=[d["modes"] for d in D.values()]; steps=[x for i,x in enumerate(M[0]) if i==0 or x!=M[0][i-1]]; A("Security hedge","Return to stream mode after quiet checkpoints","2, 1, 0 in order, same heights everywhere",dn and pre(M) and steps==[0,2,1,0],steps)
        t=tx(42,0,43,1); send(c,t); ok=wait(lambda: 3 in tiers(c,t)); A("Security hedge","Stream mode after recovery","all three tiers reported",tiers(c,t)==[1,2,3],tiers(c,t))
    finally: c.stop()
    c=mk(bench=0)
    try:
        a,b=tx(1,0,2,700),tx(1,0,3,700); send(c,a,(0,1,2,3)); send(c,b,(4,5,6)); wait(lambda: all(max(d["modes"])==1 for d in c.dumps().values())); D=c.dumps(); ap=[d["applied"].get(K(1,0)) for d in D.values()]; A("Byzantine clients","Double spend split 4 to 3, honest validators","neither side certified, no fork",not any(ap),ap)
        up=[d["modes"].index(1) if 1 in d["modes"] else -1 for d in D.values()]; A("Security hedge","Proven client conflict","guarded mode at the same height everywhere",len(set(up))==1 and up[0]>0,up)
        w=wait(lambda: min(d["modes"][d["ck"]] for d in c.dumps().values())==1,6,.02); t=tx(40,0,41,1); send(c,t); got=wait(lambda: 2 in tiers(c,t)); A("Security hedge","Guarded mode","provisional tier withheld",w and got and 1 not in tiers(c,t),tiers(c,t))
        t=tx(1,1,2,1); send(c,t); time.sleep(.5); t2=tx(44,0,45,1); send(c,t2); ok=allhave(c,t2); A("Byzantine clients","Effect on other accounts","unrelated payments still certify",ok,ok)
    finally: c.stop()
    c,a,b=split(5,(0,1,2),(3,4),(5,6))
    try:
        wait(lambda: any(c.dump(i)["forks"] for i in range(3,7)),4); time.sleep(.5); D={i:c.dump(i) for i in range(3,7)}; fk=sum(bool(d["forks"]) for d in D.values()); A("Beyond the bound","3 of 7 equivocate, q=5 (2q-n=3)","fork is possible and is detected",fk>0,[d["forks"] for d in D.values()])
        A("Beyond the bound","Attribution after the fork","exactly validators 0, 1, 2 named; voting halts",all(d["culprits"]==[0,1,2] and d["halted"] for d in D.values()),[(d["culprits"],d["halted"]) for d in D.values()])
    finally: c.stop()
    c,a,b=split(6,(0,1,2),(3,4),(5,6))
    try: time.sleep(2); D={i:c.dump(i) for i in range(3,7)}; A("Beyond the bound","Same attack with q=6 (2q-n=5)","payment stalls, no fork",not any(d["forks"] for d in D.values()) and not any(d["applied"].get(K(1,0)) for d in D.values()),[d["applied"].get(K(1,0)) for d in D.values()])
    finally: c.stop()
    # --- crashes and partitions
    for q,kl,live in ((5,2,True),(5,3,False),(6,1,True),(6,2,False)):
        c=mk(q=q)
        try:
            [c.kill(i) for i in range(kl)]; t=tx(1,0,2,1); al=range(kl,7); send(c,t,al); ok=allhave(c,t,al,3); D={i:c.dump(i) for i in al}; A("Crashes and partitions",f"{kl} of 7 crashed, q={q}","certifies" if live else "stalls, no fork",ok==live and not any(d["forks"] for d in D.values()),ok)
        finally: c.stop()
    def part(c,G):
        for g in G:
            for i in g: c.ctrl(i,"block "+",".join(str(j) for h in G if h is not g for j in h))
    c=mk()
    try:
        part(c,((0,1,2),(3,4,5,6))); time.sleep(.1); T=[tx(s,0,50,1) for s in range(20)]; [send(c,t) for t in T]; time.sleep(1.5); D=c.dumps(); A("Crashes and partitions","Partition 3 | 4","both sides stop, no fork",all(d["applied_n"]==0 for d in D.values()),[d["applied_n"] for d in D.values()])
        [c.ctrl(i,"block ") for i in range(7)]; [send(c,t) for t in T]; ok=all(allhave(c,t) for t in T); D=c.dumps(); A("Crashes and partitions","Partition 3 | 4 heals, client resends","all certified, identical state",ok and same(D),ok)
    finally: c.stop()
    c=mk()
    try:
        part(c,((0,1),(2,3,4,5,6))); time.sleep(.1); T=[tx(s,0,50,1) for s in range(20)]; [send(c,t,range(2,7)) for t in T]; ok=all(allhave(c,t,range(2,7)) for t in T); D=c.dumps(); A("Crashes and partitions","Partition 2 | 5","majority certifies, minority stays put",ok and D[0]["applied_n"]==0,[d["applied_n"] for d in D.values()])
        time.sleep(2.5); [c.ctrl(i,"block ") for i in range(7)]; ok=wait(lambda: (lambda D: same(D) and all(d["applied_n"]==20 for d in D.values()))(c.dumps()),15); D=c.dumps(); A("Crashes and partitions","Partition 2 | 5 heals, no client help","minority catches up from checkpoints",ok and pre([d["digs"] for d in D.values()]),[d["applied_n"] for d in D.values()])
    finally: c.stop()
    c=mk()
    try:
        k=c.dump(1)["ck"]; c.kill(k%7); al=[i for i in range(7) if i!=k%7]; t=tx(1,0,2,1); t0=time.time(); send(c,t,al); ok=allhave(c,t,al); dt=time.time()-t0; ck=wait(lambda: 3 in tiers(c,t),12); A("Crashes and partitions","Checkpoint leader crashed","payment certifies at once, checkpoint follows after rotation",ok and dt<1 and ck,(round(dt,3),ck))
    finally: c.stop()
if __name__=="__main__":
    import sys
    for r in range(int(sys.argv[1])): run(r)
    d=pd.DataFrame(R); d.to_csv(sys.argv[2],index=False); print(d.passed.sum(),"/",len(d)); print(d[~d.passed].to_string())
