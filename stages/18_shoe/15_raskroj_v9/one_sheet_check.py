# точный перебор гильотинных раскладок: для каждого набора деталей — минимальные габариты (Парето)
from functools import lru_cache
K=4; UL,UW=2780,2050
def feasible(part_len, shelves):
    kinds=[((2222,778),1),((778,710.5),1),((778,682.5),1),((778,662.5),1),((part_len,662.5),1)]
    if shelves: kinds.append(((338,662.5),shelves))
    cnt=tuple(n for _,n in kinds)
    def pareto(s):
        s=sorted(set(s)); out=[]; best=1e9
        for w,h in s:
            if h<best-1e-9: out.append((w,h)); best=h
        return tuple(out)
    @lru_cache(None)
    def F(c):
        r=[]
        if sum(c)==1:
            a,b=kinds[c.index(1)][0]
            return pareto([p for p in ((a,b),(b,a)) if p[0]<=UL and p[1]<=UW])
        def subs(i,cur):
            if i==len(c): yield tuple(cur); return
            for v in range(c[i]+1): yield from subs(i+1,cur+[v])
        for a in subs(0,[]):
            d=tuple(x-y for x,y in zip(c,a))
            if sum(a)==0 or sum(d)==0 or a>d: continue
            for w1,h1 in F(a):
                for w2,h2 in F(d):
                    if w1+w2+K<=UL: r.append((w1+w2+K,max(h1,h2)))
                    if h1+h2+K<=UW: r.append((max(w1,w2),h1+h2+K))
        return pareto(r)
    return bool(F(cnt))
print('1300 + 4 полки:',feasible(1300,4),'| 1300 + 3:',feasible(1300,3),'| 1300 без полок:',feasible(1300,0))
lo=next(v for v in range(1300,1199,-1) if feasible(v,4)); print('макс. высота на одном листе (4 полки):',lo)
