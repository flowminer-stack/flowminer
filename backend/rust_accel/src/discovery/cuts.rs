//! Cut detection for the Inductive Miner on a dense directly-follows graph.
//!
//! The activities of a graph are numbered 0..n in sorted order and every
//! relation is a bit matrix, so the four cuts cost about n²/64 word
//! operations plus a pass over the edges. That matters for the
//! activity-concurrent fall-through, which tries every activity and checks
//! all four cuts on the graph without it. With hash sets and a pairwise scan
//! that took about a minute on a log with 333 activities.
//!
//! The cuts follow Leemans et al. (IM, BPM 2013) with the group order, merge
//! rules and tie-breaks of the IM port in `inductive.rs`; the parity tests
//! compare the trees with pm4py.

use rustc_hash::FxHashSet;

use crate::inductive::Dfg;

// ── bit sets ─────────────────────────────────────────────────────────

#[derive(Clone)]
pub(crate) struct Bits {
    w: Vec<u64>,
}

impl Bits {
    pub(crate) fn new(n: usize) -> Self {
        Bits { w: vec![0; n.div_ceil(64)] }
    }
    fn full(n: usize) -> Self {
        let mut b = Bits::new(n);
        for i in 0..n {
            b.set(i);
        }
        b
    }
    #[inline]
    pub(crate) fn set(&mut self, i: usize) {
        self.w[i >> 6] |= 1 << (i & 63);
    }
    #[inline]
    fn clear(&mut self, i: usize) {
        self.w[i >> 6] &= !(1 << (i & 63));
    }
    #[inline]
    pub(crate) fn get(&self, i: usize) -> bool {
        self.w[i >> 6] >> (i & 63) & 1 == 1
    }
    fn count(&self) -> usize {
        self.w.iter().map(|x| x.count_ones() as usize).sum()
    }
    fn or(&mut self, o: &Bits) {
        for (a, b) in self.w.iter_mut().zip(&o.w) {
            *a |= *b;
        }
    }
    /// self ⊆ o
    fn subset_of(&self, o: &Bits) -> bool {
        self.w.iter().zip(&o.w).all(|(a, b)| a & !b == 0)
    }
    fn intersects(&self, o: &Bits) -> bool {
        self.w.iter().zip(&o.w).any(|(a, b)| a & b != 0)
    }
    pub(crate) fn ones(&self) -> impl Iterator<Item = usize> + '_ {
        self.w.iter().enumerate().flat_map(|(k, &x)| {
            let mut x = x;
            std::iter::from_fn(move || {
                if x == 0 {
                    return None;
                }
                let t = x.trailing_zeros() as usize;
                x &= x - 1;
                Some(k * 64 + t)
            })
        })
    }
}

// ── the dense graph ──────────────────────────────────────────────────

pub(crate) struct Dense {
    pub(crate) n: usize,
    /// activity id of each index, ascending
    pub(crate) ids: Vec<u32>,
    out: Vec<Bits>,
    inn: Vec<Bits>,
    /// distinct edges, ascending
    pub(crate) edges: Vec<(usize, usize)>,
    pub(crate) start: Bits,
    pub(crate) end: Bits,
}

impl Dense {
    /// `ids` ascending; edge, start and end indices refer to `ids`.
    pub(crate) fn new(
        ids: Vec<u32>,
        edges: impl IntoIterator<Item = (usize, usize)>,
        start: Bits,
        end: Bits,
    ) -> Self {
        let n = ids.len();
        let mut out = vec![Bits::new(n); n];
        let mut inn = vec![Bits::new(n); n];
        for (a, b) in edges {
            out[a].set(b);
            inn[b].set(a);
        }
        let mut el = Vec::new();
        for (a, row) in out.iter().enumerate() {
            for b in row.ones() {
                el.push((a, b));
            }
        }
        Dense { n, ids, out, inn, edges: el, start, end }
    }

    pub(crate) fn from_dfg(dfg: &Dfg) -> Self {
        let ids = dfg.vertices.clone();
        let idx = |a: u32| ids.binary_search(&a).expect("edge endpoint is a vertex");
        let n = ids.len();
        let mut start = Bits::new(n);
        for &a in &dfg.start {
            start.set(idx(a));
        }
        let mut end = Bits::new(n);
        for &a in &dfg.end {
            end.set(idx(a));
        }
        let edges: Vec<(usize, usize)> = dfg.edges.iter().map(|&(a, b)| (idx(a), idx(b))).collect();
        Dense::new(ids, edges, start, end)
    }

    fn to_sets(&self, groups: Vec<Vec<usize>>) -> Vec<FxHashSet<u32>> {
        groups.into_iter().map(|g| g.into_iter().map(|i| self.ids[i]).collect()).collect()
    }
}

/// Connected components of the symmetric relation whose neighbours of `x`
/// are `nb(x)`, each sorted, ordered by their smallest member.
fn components<F: Fn(usize) -> Bits>(n: usize, nb: F) -> Vec<Vec<usize>> {
    let mut unvisited = Bits::full(n);
    let mut groups = Vec::new();
    for s in 0..n {
        if !unvisited.get(s) {
            continue;
        }
        unvisited.clear(s);
        let mut group = vec![s];
        let mut stack = vec![s];
        while let Some(x) = stack.pop() {
            let mut m = nb(x);
            for (a, b) in m.w.iter_mut().zip(&unvisited.w) {
                *a &= *b;
            }
            for y in m.ones() {
                unvisited.clear(y);
                group.push(y);
                stack.push(y);
            }
        }
        group.sort_unstable();
        groups.push(group);
    }
    groups
}

// ── XOR ──────────────────────────────────────────────────────────────

fn xor_groups(d: &Dense) -> Vec<Vec<usize>> {
    components(d.n, |x| {
        let mut m = d.out[x].clone();
        m.or(&d.inn[x]);
        m
    })
}

// ── sequence ─────────────────────────────────────────────────────────

/// Strongly connected components (iterative Tarjan), in reverse
/// topological order: every component comes after the ones it reaches.
fn sccs(d: &Dense) -> (Vec<usize>, Vec<Vec<usize>>) {
    let n = d.n;
    let succ: Vec<Vec<usize>> = (0..n).map(|v| d.out[v].ones().collect()).collect();
    let mut index = vec![usize::MAX; n];
    let mut low = vec![0usize; n];
    let mut on_stack = vec![false; n];
    let mut stack: Vec<usize> = Vec::new();
    let mut comp_of = vec![usize::MAX; n];
    let mut comps: Vec<Vec<usize>> = Vec::new();
    let mut counter = 0usize;
    for root in 0..n {
        if index[root] != usize::MAX {
            continue;
        }
        let mut call: Vec<(usize, usize)> = vec![(root, 0)];
        index[root] = counter;
        low[root] = counter;
        counter += 1;
        stack.push(root);
        on_stack[root] = true;
        while let Some(&(v, k)) = call.last() {
            if k < succ[v].len() {
                let w = succ[v][k];
                call.last_mut().unwrap().1 += 1;
                if index[w] == usize::MAX {
                    index[w] = counter;
                    low[w] = counter;
                    counter += 1;
                    stack.push(w);
                    on_stack[w] = true;
                    call.push((w, 0));
                } else if on_stack[w] {
                    low[v] = low[v].min(index[w]);
                }
            } else {
                call.pop();
                if let Some(&(p, _)) = call.last() {
                    low[p] = low[p].min(low[v]);
                }
                if low[v] == index[v] {
                    let mut c = Vec::new();
                    loop {
                        let w = stack.pop().unwrap();
                        on_stack[w] = false;
                        comp_of[w] = comps.len();
                        c.push(w);
                        if w == v {
                            break;
                        }
                    }
                    comps.push(c);
                }
            }
        }
    }
    (comp_of, comps)
}

/// post[v]: activities reachable from v in one or more steps, v excluded
/// (networkx `descendants`); pre[v] the same backwards.
fn reachability(d: &Dense) -> (Vec<Bits>, Vec<Bits>) {
    let n = d.n;
    let (comp_of, comps) = sccs(d);
    let mut reach: Vec<Bits> = Vec::with_capacity(comps.len());
    for (ci, c) in comps.iter().enumerate() {
        let mut r = Bits::new(n);
        let cyclic = c.len() > 1 || d.out[c[0]].get(c[0]);
        for &v in c {
            if cyclic {
                r.set(v);
            }
            for w in d.out[v].ones() {
                let cw = comp_of[w];
                if cw != ci {
                    r.set(w);
                    r.or(&reach[cw]);
                }
            }
        }
        reach.push(r);
    }
    let mut post: Vec<Bits> = (0..n).map(|v| reach[comp_of[v]].clone()).collect();
    for (v, p) in post.iter_mut().enumerate() {
        p.clear(v);
    }
    let mut pre = vec![Bits::new(n); n];
    for (u, p) in post.iter().enumerate() {
        for v in p.ones() {
            pre[v].set(u);
        }
    }
    (pre, post)
}

fn sequence_base_groups(d: &Dense) -> Option<Vec<Vec<usize>>> {
    if d.n == 0 {
        return None;
    }
    let n = d.n;
    let (pre, post) = reachability(d);
    // a and b share a group when both or neither reach the other;
    // b ∈ post[a] says a reaches b, b ∈ pre[a] says b reaches a
    let all = Bits::full(n);
    let mut groups = components(n, |x| {
        let mut m = all.clone();
        for ((a, p), q) in m.w.iter_mut().zip(&post[x].w).zip(&pre[x].w) {
            *a &= !(p ^ q);
        }
        m
    });
    groups.sort_by_key(|g| {
        let rep = g[0];
        let key = pre[rep].count() as i64 + (n as i64 - post[rep].count() as i64);
        (key, rep)
    });
    if groups.len() > 1 {
        Some(groups)
    } else {
        None
    }
}

fn strict_sequence_groups(d: &Dense) -> Option<Vec<Vec<usize>>> {
    let mut c = sequence_base_groups(d)?;
    let n = c.len();
    let big = i64::MAX / 4;
    let mut grp = vec![0usize; d.n];
    for (i, g) in c.iter().enumerate() {
        for &a in g {
            grp[a] = i;
        }
    }
    let mut mf: Vec<i64> = c.iter().map(|g| if g.iter().any(|&a| d.start.get(a)) { -big } else { big }).collect();
    let mut mt: Vec<i64> = c.iter().map(|g| if g.iter().any(|&a| d.end.get(a)) { big } else { -big }).collect();
    for &(a, b) in &d.edges {
        let (ga, gb) = (grp[a], grp[b]);
        mf[gb] = mf[gb].min(ga as i64);
        mt[ga] = mt[ga].max(gb as i64);
    }

    // skip[p]: some edge jumps over group p, a start activity sits after
    // it or an end activity before it. Recomputed after each merge, since
    // merging moves activities between groups.
    let skip_table = |grp: &[usize]| -> Vec<bool> {
        let mut diff = vec![0i64; n + 1];
        for &(a, b) in &d.edges {
            let (ga, gb) = (grp[a], grp[b]);
            if ga + 1 < gb {
                diff[ga + 1] += 1;
                diff[gb] -= 1;
            }
        }
        let max_start = d.start.ones().map(|a| grp[a] as i64).max().unwrap_or(-1);
        let min_end = d.end.ones().map(|a| grp[a] as i64).min().unwrap_or(n as i64);
        let mut run = 0i64;
        (0..n)
            .map(|p| {
                run += diff[p];
                run > 0 || (p as i64) < max_start || (p as i64) > min_end
            })
            .collect()
    };
    let mut skip = skip_table(&grp);
    for p in 0..n {
        if !skip[p] {
            continue;
        }
        let mut moved = false;
        let mut q: i64 = p as i64 - 1;
        while q >= 0 && mt[q as usize] <= p as i64 {
            let taken = std::mem::take(&mut c[q as usize]);
            moved |= !taken.is_empty();
            c[p].extend(taken);
            q -= 1;
        }
        let mut q2 = p + 1;
        while q2 < n && mf[q2] >= p as i64 {
            let taken = std::mem::take(&mut c[q2]);
            moved |= !taken.is_empty();
            c[p].extend(taken);
            q2 += 1;
        }
        if moved {
            for &a in &c[p] {
                grp[a] = p;
            }
            skip = skip_table(&grp);
        }
    }
    let out: Vec<Vec<usize>> = c.into_iter().filter(|g| !g.is_empty()).collect();
    if out.len() > 1 {
        Some(out)
    } else {
        None
    }
}

// ── concurrency ──────────────────────────────────────────────────────

fn concurrency_groups(d: &Dense) -> Option<Vec<Vec<usize>>> {
    if d.n == 0 {
        return None;
    }
    let all = Bits::full(d.n);
    // a and b share a group unless they directly follow each other both ways
    let mut groups = components(d.n, |x| {
        let mut m = all.clone();
        for ((a, o), i) in m.w.iter_mut().zip(&d.out[x].w).zip(&d.inn[x].w) {
            *a &= !(o & i);
        }
        m
    });
    groups.sort_by_key(|g| g.len());
    // a group without both a start and an end activity joins a neighbour
    let mut i = 0usize;
    while i < groups.len() && groups.len() > 1 {
        let has_start = groups[i].iter().any(|&a| d.start.get(a));
        let has_end = groups[i].iter().any(|&a| d.end.get(a));
        if has_start && has_end {
            i += 1;
            continue;
        }
        let group = groups.remove(i);
        let to = if i == 0 { 0 } else { i - 1 };
        groups[to].extend(group);
    }
    if groups.len() > 1 {
        Some(groups)
    } else {
        None
    }
}

// ── loop ─────────────────────────────────────────────────────────────

/// [do, redo]: the do part holds the start and end activities and every
/// component of the remaining graph that can't be a redo part.
fn loop_groups(d: &Dense) -> Option<Vec<Vec<usize>>> {
    if d.edges.is_empty() {
        return None;
    }
    let n = d.n;
    let mut boundary = d.start.clone();
    boundary.or(&d.end);
    // components of the graph without the start and end activities
    let inner = components(n, |x| {
        if boundary.get(x) {
            return Bits::new(n);
        }
        let mut m = d.out[x].clone();
        m.or(&d.inn[x]);
        for (a, b) in m.w.iter_mut().zip(&boundary.w) {
            *a &= !b;
        }
        m
    });
    let inner: Vec<Vec<usize>> = inner.into_iter().filter(|g| !boundary.get(g[0])).collect();

    let mut start_only = d.start.clone();
    for (a, b) in start_only.w.iter_mut().zip(&d.end.w) {
        *a &= !b;
    }
    let mut end_only = d.end.clone();
    for (a, b) in end_only.w.iter_mut().zip(&d.start.w) {
        *a &= !b;
    }
    // an activity disqualifies its component from being a redo part when it
    // directly follows a start-only activity or precedes an end-only one,
    // or when it leads into the start activities but not into all of them,
    // or is reached from the end activities but not from all of them
    let bad = |a: usize| -> bool {
        d.inn[a].intersects(&start_only)
            || d.out[a].intersects(&end_only)
            || (d.out[a].intersects(&d.start) && !d.start.subset_of(&d.out[a]))
            || (d.inn[a].intersects(&d.end) && !d.end.subset_of(&d.inn[a]))
    };
    let mut do_part: Vec<usize> = boundary.ones().collect();
    let mut redo: Vec<Vec<usize>> = Vec::new();
    for g in inner {
        if g.iter().any(|&a| bad(a)) {
            do_part.extend(g);
        } else {
            redo.push(g);
        }
    }
    let mut groups: Vec<Vec<usize>> = Vec::new();
    if !do_part.is_empty() {
        groups.push(do_part);
    }
    groups.extend(redo);
    if groups.len() <= 1 {
        return None;
    }
    let rest: Vec<usize> = groups[1..].iter().flatten().copied().collect();
    Some(vec![std::mem::take(&mut groups[0]), rest])
}

// ── entry points ─────────────────────────────────────────────────────

pub(crate) fn xor_cut(dfg: &Dfg) -> Option<Vec<FxHashSet<u32>>> {
    let d = Dense::from_dfg(dfg);
    let g = xor_groups(&d);
    if g.len() > 1 {
        Some(d.to_sets(g))
    } else {
        None
    }
}

pub(crate) fn strict_sequence_cut(dfg: &Dfg) -> Option<Vec<FxHashSet<u32>>> {
    let d = Dense::from_dfg(dfg);
    strict_sequence_groups(&d).map(|g| d.to_sets(g))
}

pub(crate) fn concurrency_cut(dfg: &Dfg) -> Option<Vec<FxHashSet<u32>>> {
    let d = Dense::from_dfg(dfg);
    concurrency_groups(&d).map(|g| d.to_sets(g))
}

pub(crate) fn loop_cut(dfg: &Dfg) -> Option<Vec<FxHashSet<u32>>> {
    let d = Dense::from_dfg(dfg);
    loop_groups(&d).map(|g| d.to_sets(g))
}

pub(crate) fn dense_has_cut(d: &Dense) -> bool {
    xor_groups(d).len() > 1
        || strict_sequence_groups(d).is_some()
        || concurrency_groups(d).is_some()
        || loop_groups(d).is_some()
}
