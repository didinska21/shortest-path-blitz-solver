"""Shortest Path Blitz: fastest solver.

Reads one case from /input/<id>.in, writes answers to /output/<id>.out.
One Dijkstra (or Dial) run per distinct query source, stopping as soon as
every target asked from that source is settled.  Exact integer distances
only -- no floats anywhere; path totals can pass 2**53.

Design:
  * parse: one read of the whole file, list(map(int, data.split()))
  * adjacency: flat CSR arrays (start / to / wt) built in two passes
  * queries grouped by source; repeated (s, t) pairs answered once
  * dist array reused across sources with a touched-list reset
  * heap Dijkstra with packed integer keys (d << 15 | v), falling back
    to (d, v) tuples if a graph ever had >= 2**15 nodes
  * Dial's algorithm with cyclic buckets + bitmask advance when the
    graph is branchy and every weight is small (max weight <= 64):
    the many-ties shape (weights 0/1/2, thousands of zero edges)
  * s == t answers 0 without searching; unreachable stays -1
"""

import os
from heapq import heappop, heappush

INF = 1 << 62


def _run_heap(s, tgt, ans, dist, touched, start, to, wt, packed):
    """Dijkstra from s; tgt maps target -> list of query indices."""
    rem = len(tgt)
    if s in tgt:
        for qi in tgt[s]:
            ans[qi] = 0
        rem -= 1
        if rem == 0:
            return
    tset = set(tgt)
    tset.discard(s)  # s == t already answered; popping s must not settle it
    dist[s] = 0
    touched.append(s)
    if packed:
        heap = [s]
        while heap:
            k = heappop(heap)
            d = k >> 15
            u = k & 32767
            if d != dist[u]:
                continue
            if u in tset:
                for qi in tgt[u]:
                    ans[qi] = d
                rem -= 1
                if rem == 0:
                    return
            for i in range(start[u], start[u + 1]):
                v = to[i]
                nd = d + wt[i]
                if nd < dist[v]:
                    if dist[v] == INF:
                        touched.append(v)
                    dist[v] = nd
                    heappush(heap, (nd << 15) | v)
    else:
        heap = [(0, s)]
        while heap:
            d, u = heappop(heap)
            if d != dist[u]:
                continue
            if u in tset:
                for qi in tgt[u]:
                    ans[qi] = d
                rem -= 1
                if rem == 0:
                    return
            for i in range(start[u], start[u + 1]):
                v = to[i]
                nd = d + wt[i]
                if nd < dist[v]:
                    if dist[v] == INF:
                        touched.append(v)
                    dist[v] = nd
                    heappush(heap, (nd, v))


def _run_dial(s, tgt, ans, dist, touched, start, to, wt, nb, buckets, bits):
    """Dial's algorithm from s with cyclic buckets of size nb = maxw + 1.

    All edge weights are <= nb - 1, so every queued distance lies in
    [cur, cur + nb - 1] and bucket index dist % nb is unambiguous.
    A bitmask of non-empty buckets jumps straight to the next distance.
    """
    rem = len(tgt)
    if s in tgt:
        for qi in tgt[s]:
            ans[qi] = 0
        rem -= 1
        if rem == 0:
            return
    for b in buckets:
        if b:
            del b[:]
    tset = set(tgt)
    tset.discard(s)  # s == t already answered; popping s must not settle it
    dist[s] = 0
    touched.append(s)
    buckets[0].append(s)
    mask = 1
    pending = 1
    cur = 0
    bi = 0
    while pending:
        b = buckets[bi]
        while b:
            u = b.pop()
            pending -= 1
            if dist[u] != cur:
                continue
            if u in tset:
                for qi in tgt[u]:
                    ans[qi] = cur
                rem -= 1
                if rem == 0:
                    return
            for i in range(start[u], start[u + 1]):
                v = to[i]
                nd = cur + wt[i]
                if nd < dist[v]:
                    if dist[v] == INF:
                        touched.append(v)
                    dist[v] = nd
                    r = nd % nb
                    bb = buckets[r]
                    if not bb:
                        mask |= bits[r]
                    bb.append(v)
                    pending += 1
        if not b:
            mask &= ~bits[bi]
        if not pending:
            break
        if not mask:
            break
        mm = mask >> bi
        if mm:
            delta = (mm & -mm).bit_length() - 1
        else:
            delta = (nb - bi) + (mask & -mask).bit_length() - 1
        cur += delta
        bi += delta
        if bi >= nb:
            bi -= nb


def main():
    fname = sorted(os.listdir("/input"))[0]
    oid = fname[:-3] if fname.endswith(".in") else fname
    with open("/input/" + fname, "rb") as f:
        data = f.read()
    a = list(map(int, data.split()))
    n = a[0]
    m = a[1]
    q = a[2]

    # Queries grouped by source: source -> {target: [query indices]}.
    srcmap = {}
    base = 3 + 3 * m
    for qi in range(q):
        s = a[base + 2 * qi]
        t = a[base + 2 * qi + 1]
        d = srcmap.get(s)
        if d is None:
            srcmap[s] = {t: [qi]}
        else:
            lst = d.get(t)
            if lst is None:
                d[t] = [qi]
            else:
                lst.append(qi)

    ans = [-1] * q
    if m == 0:
        # No edges: only s == t is reachable, at distance 0.
        for s, tgt in srcmap.items():
            if s in tgt:
                for qi in tgt[s]:
                    ans[qi] = 0
    else:
        # CSR adjacency in two passes over the token list (no edge storage).
        deg = [0] * n
        maxw = 0
        j = 3
        for _ in range(m):
            deg[a[j]] += 1
            w = a[j + 2]
            if w > maxw:
                maxw = w
            j += 3
        start = [0] * (n + 1)
        s = 0
        for i in range(n):
            s += deg[i]
            start[i + 1] = s
        to = [0] * m
        wt = [0] * m
        ptr = start[:]
        j = 3
        for _ in range(m):
            u = a[j]
            k = ptr[u]
            ptr[u] = k + 1
            to[k] = a[j + 1]
            wt[k] = a[j + 2]
            j += 3

        # Dial wins on branchy small-weight graphs (the many-ties shape);
        # chains and heavy-weight graphs go to the heap.
        use_dial = maxw <= 64 and m >= 2 * n
        if use_dial:
            nb = maxw + 1
            buckets = [[] for _ in range(nb)]
            bits = [1 << r for r in range(nb)]
        else:
            nb = 0
            buckets = None
            bits = None
        packed = n < 32768
        dist = [INF] * n
        touched = []
        for s, tgt in srcmap.items():
            if use_dial:
                _run_dial(s, tgt, ans, dist, touched, start, to, wt,
                          nb, buckets, bits)
            else:
                _run_heap(s, tgt, ans, dist, touched, start, to, wt,
                          packed)
            for v in touched:
                dist[v] = INF
            touched.clear()

    os.makedirs("/output", exist_ok=True)
    with open("/output/" + oid + ".out", "w") as f:
        f.write("\n".join(map(str, ans)) + "\n")


main()
