# какая верхняя полка входит на тот же белый лист: python3 top_shelf_check.py <полок наверху> <мелких полок>
from functools import lru_cache
K=4; UL,UW=2780,2050
def solve(kinds):
    kinds=[k for k in kinds if k[1]]
    cnt=tuple(n for _,n in kinds)
    def pareto(s):
        out=[]; best=1e9
        for t in sorted(s,key=lambda t:(t[0],t[1])):
            if t[1]<best-1e-9: out.append(t); best=t[1]
        return tuple(out)
    @lru_cache(None)
    def F(c):
        if sum(c)==1:
            i=c.index(1); a,b=kinds[i][0]
            return pareto([(p[0],p[1],(i,p)) for p in ((a,b),(b,a)) if p[0]<=UL and p[1]<=UW])
        r=[]
        def subs(i,cur):
            if i==len(c): yield tuple(cur); return
            for v in range(c[i]+1): yield from subs(i+1,cur+[v])
        for a in subs(0,[]):
            d=tuple(x-y for x,y in zip(c,a))
            if sum(a)==0 or sum(d)==0 or a>d: continue
            for w1,h1,t1 in F(a):
                for w2,h2,t2 in F(d):
                    if w1+w2+K<=UL: r.append((w1+w2+K,max(h1,h2),('x',t1,t2)))
                    if h1+h2+K<=UW: r.append((max(w1,w2),h1+h2+K,('y',t1,t2)))
        return pareto(r)
    return F(cnt)
base=[((2222,778),1),((778,710.5),1),((778,682.5),1),((1258,662.5),1)]
import sys
tops,small=map(int,sys.argv[1:3])
ok=lambda d: bool(solve(base+[((778,662.5),1),((776,d),tops),((338,662.5),small)]))
if not ok(250): print(tops,small,'нет даже 250'); sys.exit()
lo,hi=250,663
while hi-lo>1:
    m=(lo+hi)//2
    if ok(m): lo=m
    else: hi=m
print('полок наверху',tops,'мелких',small,'макс. глубина распила',lo)
