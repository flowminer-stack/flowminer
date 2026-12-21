//! Event log as traces of activity codes, the input of the miners here.

/// One trace per case, in case-code order; events ordered by timestamp,
/// then by row (a stable sort, like pandas' mergesort).
pub(crate) struct Log {
    pub(crate) traces: Vec<Vec<u32>>,
    pub(crate) labels: Vec<String>,
}

pub(crate) fn traces(cases: &[i32], acts: &[i32], ts: &[i64], labels: Vec<String>) -> Log {
    let mut order: Vec<u32> = (0..cases.len() as u32).collect();
    order.sort_by(|&a, &b| {
        let (a, b) = (a as usize, b as usize);
        cases[a].cmp(&cases[b]).then(ts[a].cmp(&ts[b])).then(a.cmp(&b))
    });
    let mut out: Vec<Vec<u32>> = Vec::new();
    let mut prev: Option<i32> = None;
    for &i in &order {
        let i = i as usize;
        if prev != Some(cases[i]) {
            out.push(Vec::new());
            prev = Some(cases[i]);
        }
        out.last_mut().unwrap().push(acts[i] as u32);
    }
    Log { traces: out, labels }
}
