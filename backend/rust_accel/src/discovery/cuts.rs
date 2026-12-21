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

fn ones(s: &[u64]) -> impl Iterator<Item = usize> + '_ {
    s.iter().enumerate().flat_map(|(k, &x)| {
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

#[inline]
fn get(s: &[u64], i: usize) -> bool {
    s[i >> 6] >> (i & 63) & 1 == 1
}

#[inline]
fn set(s: &mut [u64], i: usize) {
    s[i >> 6] |= 1 << (i & 63);
}

#[inline]
fn clear(s: &mut [u64], i: usize) {
    s[i >> 6] &= !(1 << (i & 63));
}

fn intersects(a: &[u64], b: &[u64]) -> bool {
    a.iter().zip(b).any(|(x, y)| x & y != 0)
}

/// a ⊆ b
fn subset_of(a: &[u64], b: &[u64]) -> bool {
    a.iter().zip(b).all(|(x, y)| x & !y == 0)
}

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
        set(&mut self.w, i);
    }
    #[inline]
    pub(crate) fn get(&self, i: usize) -> bool {
        get(&self.w, i)
    }
    pub(crate) fn ones(&self) -> impl Iterator<Item = usize> + '_ {
        ones(&self.w)
    }
}

/// n×n bit matrix, one row per activity, stored flat.
struct Mat {
    w: usize,
    d: Vec<u64>,
}

impl Mat {
    fn new(n: usize) -> Self {
        let w = n.div_ceil(64);
        Mat { w, d: vec![0; w * n] }
    }
    #[inline]
    fn row(&self, i: usize) -> &[u64] {
        &self.d[i * self.w..(i + 1) * self.w]
    }
    #[inline]
    fn set(&mut self, i: usize, j: usize) {
        set(&mut self.d[i * self.w..(i + 1) * self.w], j);
    }
}

// ── the dense graph ──────────────────────────────────────────────────

pub(crate) struct Dense {
    pub(crate) n: usize,
    /// activity id of each index, ascending
    pub(crate) ids: Vec<u32>,
    out: Mat,
    inn: Mat,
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
        let mut out = Mat::new(n);
        let mut inn = Mat::new(n);
        for (a, b) in edges {
            out.set(a, b);
            inn.set(b, a);
        }
        let mut el = Vec::new();
        for a in 0..n {
            for b in ones(out.row(a)) {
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

/// Connected components of a symmetric relation over 0..n. `nb(x, buf)`
/// writes the neighbours of `x` into `buf` (bits past n may be anything).
/// Each component is sorted; components are ordered by their smallest
/// member.
fn components<F: FnMut(usize, &mut [u64])>(n: usize, mut nb: F) -> Vec<Vec<usize>> {
    let mut unvisited = Bits::full(n);
    let mut buf = vec![0u64; n.div_ceil(64)];
    let mut groups = Vec::new();
    for s in 0..n {
        if !unvisited.get(s) {
            continue;
        }
        clear(&mut unvisited.w, s);
        let mut group = vec![s];
        let mut stack = vec![s];
        while let Some(x) = stack.pop() {
            nb(x, &mut buf);
            for (a, b) in buf.iter_mut().zip(&unvisited.w) {
                *a &= *b;
            }
            for y in ones(&buf) {
                clear(&mut unvisited.w, y);
                group.push(y);
                stack.push(y);
            }
        }
        group.sort_unstable();
        groups.push(group);
    }
    groups
}

/// Activities reachable from `s` along the rows of `m`, `s` included.
fn reach_from(m: &Mat, n: usize, s: usize) -> Bits {
    let mut seen = Bits::new(n);
    seen.set(s);
    let mut stack = vec![s];
    let mut buf = vec![0u64; m.w];
    while let Some(x) = stack.pop() {
        for ((b, r), v) in buf.iter_mut().zip(m.row(x)).zip(&seen.w) {
            *b = r & !v;
        }
        for y in ones(&buf) {
            seen.set(y);
            stack.push(y);
        }
    }
    seen
}

// ── XOR ──────────────────────────────────────────────────────────────

fn xor_groups(d: &Dense) -> Vec<Vec<usize>> {
    components(d.n, |x, buf| {
        for ((b, o), i) in buf.iter_mut().zip(d.out.row(x)).zip(d.inn.row(x)) {
            *b = o | i;
        }
    })
}

// ── sequence ─────────────────────────────────────────────────────────

/// Strongly connected components (iterative Tarjan), in reverse
/// topological order: every component comes after the ones it reaches.
fn sccs(d: &Dense) -> (Vec<usize>, Vec<Vec<usize>>) {
    let n = d.n;
    // successor lists, flat (the edge list is sorted by source)
    let mut off = vec![0usize; n + 1];
    for &(a, _) in &d.edges {
        off[a + 1] += 1;
    }
    for i in 0..n {
        off[i + 1] += off[i];
    }
    let succ: Vec<usize> = d.edges.iter().map(|&(_, b)| b).collect();
    let mut index = vec![usize::MAX; n];
    let mut low = vec![0usize; n];
    let mut on_stack = vec![false; n];
    let mut stack: Vec<usize> = Vec::new();
    let mut comp_of = vec![usize::MAX; n];
    let mut comps: Vec<Vec<usize>> = Vec::new();
    let mut counter = 0usize;
    let mut call: Vec<(usize, usize)> = Vec::new();
    for root in 0..n {
        if index[root] != usize::MAX {
            continue;
        }
        call.push((root, off[root]));
        index[root] = counter;
        low[root] = counter;
        counter += 1;
        stack.push(root);
        on_stack[root] = true;
        while let Some(&(v, k)) = call.last() {
            if k < off[v + 1] {
                let w = succ[k];
                call.last_mut().unwrap().1 += 1;
                if index[w] == usize::MAX {
                    index[w] = counter;
                    low[w] = counter;
                    counter += 1;
                    stack.push(w);
                    on_stack[w] = true;
                    call.push((w, off[w]));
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

fn sequence_base_groups(d: &Dense) -> Option<Vec<Vec<usize>>> {
    let n = d.n;
    if n <= 1 {
        return None;
    }
    // Activities that reach each other share a group, so a strongly
    // connected graph is one group. Checking that from activity 0 is cheap
    // and is the usual case in the activity-concurrent fall-through.
    let all = Bits::full(n);
    if reach_from(&d.out, n, 0).w == all.w && reach_from(&d.inn, n, 0).w == all.w {
        return None;
    }

    // Work on the strongly connected components: two activities in
    // different components share a group when neither reaches the other.
    let (comp_of, comps) = sccs(d);
    let nc = comps.len();
    let cw = nc.div_ceil(64);
    // post[c] / pre[c]: components reachable from / reaching c, c excluded
    let mut post = vec![0u64; nc * cw];
    let mut pre = vec![0u64; nc * cw];
    let mut stamp = vec![usize::MAX; nc];
    // Tarjan lists a component after every component it reaches
    for c in 0..nc {
        for &v in &comps[c] {
            for w in ones(d.out.row(v)) {
                let cs = comp_of[w];
                if cs != c && stamp[cs] != c {
                    stamp[cs] = c;
                    let (lo, hi) = post.split_at_mut(c * cw);
                    let dst = &mut hi[..cw];
                    for (a, b) in dst.iter_mut().zip(&lo[cs * cw..(cs + 1) * cw]) {
                        *a |= b;
                    }
                    set(dst, cs);
                }
            }
        }
    }
    stamp.iter_mut().for_each(|s| *s = usize::MAX);
    for c in (0..nc).rev() {
        for &v in &comps[c] {
            for u in ones(d.inn.row(v)) {
                let cp = comp_of[u];
                if cp != c && stamp[cp] != c {
                    stamp[cp] = c;
                    let (lo, hi) = pre.split_at_mut(cp * cw);
                    let dst = &mut lo[c * cw..(c + 1) * cw];
                    for (a, b) in dst.iter_mut().zip(&hi[..cw]) {
                        *a |= b;
                    }
                    set(dst, cp);
                }
            }
        }
    }
    let size: Vec<usize> = comps.iter().map(|c| c.len()).collect();
    let cyclic: Vec<bool> = comps.iter().map(|c| c.len() > 1 || get(d.out.row(c[0]), c[0])).collect();
    // activities an activity of component c reaches (or is reached from),
    // the activity itself excluded
    let reach_count = |m: &[u64], c: usize| -> usize {
        let own = if cyclic[c] { size[c] - 1 } else { 0 };
        ones(&m[c * cw..(c + 1) * cw]).map(|x| size[x]).sum::<usize>() + own
    };
    let cgroups = components(nc, |c, buf| {
        for ((b, p), q) in buf.iter_mut().zip(&post[c * cw..(c + 1) * cw]).zip(&pre[c * cw..(c + 1) * cw]) {
            *b = !(p | q);
        }
    });
    let mut groups: Vec<(i64, usize, Vec<usize>)> = cgroups
        .into_iter()
        .map(|cg| {
            let mut g: Vec<usize> = cg.iter().flat_map(|&c| comps[c].iter().copied()).collect();
            g.sort_unstable();
            let rep = g[0];
            let c = comp_of[rep];
            let key = reach_count(&pre, c) as i64 + (n as i64 - reach_count(&post, c) as i64);
            (key, rep, g)
        })
        .collect();
    groups.sort_by_key(|&(key, rep, _)| (key, rep));
    if groups.len() > 1 {
        Some(groups.into_iter().map(|(_, _, g)| g).collect())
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
    // a and b share a group unless they directly follow each other both ways
    let mut groups = components(d.n, |x, buf| {
        for ((b, o), i) in buf.iter_mut().zip(d.out.row(x)).zip(d.inn.row(x)) {
            *b = !(o & i);
        }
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
    let boundary: Vec<u64> = d.start.w.iter().zip(&d.end.w).map(|(s, e)| s | e).collect();
    // components of the graph without the start and end activities
    let inner = components(n, |x, buf| {
        if get(&boundary, x) {
            buf.iter_mut().for_each(|b| *b = 0);
            return;
        }
        for (((b, o), i), y) in buf.iter_mut().zip(d.out.row(x)).zip(d.inn.row(x)).zip(&boundary) {
            *b = (o | i) & !y;
        }
    });
    let inner: Vec<Vec<usize>> = inner.into_iter().filter(|g| !get(&boundary, g[0])).collect();

    let start_only: Vec<u64> = d.start.w.iter().zip(&d.end.w).map(|(s, e)| s & !e).collect();
    let end_only: Vec<u64> = d.end.w.iter().zip(&d.start.w).map(|(e, s)| e & !s).collect();
    // an activity disqualifies its component from being a redo part when it
    // directly follows a start-only activity or precedes an end-only one,
    // or when it leads into the start activities but not into all of them,
    // or is reached from the end activities but not from all of them
    let bad = |a: usize| -> bool {
        let (o, i) = (d.out.row(a), d.inn.row(a));
        intersects(i, &start_only)
            || intersects(o, &end_only)
            || (intersects(o, &d.start.w) && !subset_of(&d.start.w, o))
            || (intersects(i, &d.end.w) && !subset_of(&d.end.w, i))
    };
    let mut do_part: Vec<usize> = ones(&boundary).collect();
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
