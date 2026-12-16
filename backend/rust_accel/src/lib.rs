//! FlowMiner Rust acceleration layer.
//!
//! High-performance replacements for hot-path process mining algorithms.
//! All functions accept categorically-encoded numpy arrays to minimize
//! Python↔Rust marshalling overhead.
//!
//! Timestamps are always passed as int64 nanoseconds since epoch.
//! The Python wrapper (`app.services.rust_accel`) handles the conversion
//! from pandas datetime columns.

use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyTuple};
use rustc_hash::FxHashMap;

mod inductive;

// ── helpers ──────────────────────────────────────────────────────────

/// Build a (case, timestamp, row-index) stable sort order.
fn build_order(cases: &[i32], ts: &[i64]) -> Vec<u32> {
    let n = cases.len();
    let mut order: Vec<u32> = (0..n as u32).collect();
    order.sort_unstable_by(|&a, &b| {
        let a = a as usize;
        let b = b as usize;
        cases[a]
            .cmp(&cases[b])
            .then_with(|| ts[a].cmp(&ts[b]))
            .then_with(|| a.cmp(&b))
    });
    order
}

fn median_sorted(v: &mut Vec<f64>) -> f64 {
    if v.is_empty() {
        return 0.0;
    }
    v.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let n = v.len();
    if n % 2 == 1 {
        v[n / 2]
    } else {
        (v[n / 2 - 1] + v[n / 2]) / 2.0
    }
}

/// Linear-interpolation percentile on an already-sorted slice — matches
/// numpy.percentile's default ("linear") method.
fn percentile_sorted(v: &[f64], p: f64) -> f64 {
    if v.is_empty() {
        return 0.0;
    }
    let n = v.len();
    if n == 1 {
        return v[0];
    }
    let rank = p / 100.0 * (n - 1) as f64;
    let lo = rank.floor() as usize;
    let hi = rank.ceil() as usize;
    if lo == hi {
        return v[lo];
    }
    // numpy's _lerp, bit for bit: it interpolates from the nearer end, so a
    // value that sits exactly on a threshold compares the same on both paths.
    let gamma = rank - lo as f64;
    let diff = v[hi] - v[lo];
    if gamma >= 0.5 {
        v[hi] - diff * (1.0 - gamma)
    } else {
        v[lo] + diff * gamma
    }
}

// ── DFG discovery ───────────────────────────────────────────────────

/// Discover a Directly-Follows Graph from categorically-encoded arrays.
/// Returns (dfg_dict, start_activities, end_activities).
#[pyfunction]
fn discover_dfg<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyTuple>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    let mut dfg_counts = vec![0u64; n_acts * n_acts];
    let mut start_counts = vec![0u64; n_acts];
    let mut end_counts = vec![0u64; n_acts];

    if n == 0 {
        let d = PyDict::new(py);
        let s = PyDict::new(py);
        let e = PyDict::new(py);
        return Ok(PyTuple::new(py, &[d.into_any(), s.into_any(), e.into_any()])?);
    }

    let order = build_order(cases, ts);

    // Start and end activities are listed in the order they first occur,
    // walking the cases in order. pm4py's get_start_activities and
    // get_end_activities build a Counter over the cases the same way, so the
    // dicts (and the lists the API derives from them) come out in the same
    // order on both paths.
    let mut start_order: Vec<usize> = Vec::new();
    let mut end_order: Vec<usize> = Vec::new();
    let mut count_start = |a: usize, counts: &mut Vec<u64>| {
        if counts[a] == 0 { start_order.push(a); }
        counts[a] += 1;
    };
    let mut count_end = |a: usize, counts: &mut Vec<u64>| {
        if counts[a] == 0 { end_order.push(a); }
        counts[a] += 1;
    };

    let first = order[0] as usize;
    let mut prev_case = cases[first];
    let mut prev_act = acts[first] as usize;
    count_start(prev_act, &mut start_counts);

    for &idx in &order[1..] {
        let idx = idx as usize;
        let cur_case = cases[idx];
        let cur_act = acts[idx] as usize;

        if cur_case == prev_case {
            dfg_counts[prev_act * n_acts + cur_act] += 1;
        } else {
            count_end(prev_act, &mut end_counts);
            count_start(cur_act, &mut start_counts);
        }
        prev_case = cur_case;
        prev_act = cur_act;
    }
    count_end(prev_act, &mut end_counts);

    let dfg_dict = PyDict::new(py);
    for from_id in 0..n_acts {
        for to_id in 0..n_acts {
            let c = dfg_counts[from_id * n_acts + to_id];
            if c > 0 {
                let key = PyTuple::new(py, &[&act_labels[from_id], &act_labels[to_id]])?;
                dfg_dict.set_item(key, c)?;
            }
        }
    }

    let sa_dict = PyDict::new(py);
    for &i in &start_order {
        sa_dict.set_item(&act_labels[i], start_counts[i])?;
    }
    let ea_dict = PyDict::new(py);
    for &i in &end_order {
        ea_dict.set_item(&act_labels[i], end_counts[i])?;
    }

    Ok(PyTuple::new(py, &[dfg_dict.into_any(), sa_dict.into_any(), ea_dict.into_any()])?)
}

// ── Performance DFG ─────────────────────────────────────────────────

/// Discover a performance DFG with per-edge mean durations (seconds).
/// Returns (perf_dfg_dict, start_activities, end_activities).
#[pyfunction]
fn discover_performance_dfg<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyTuple>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    let mut edge_durations: Vec<Vec<f64>> = vec![Vec::new(); n_acts * n_acts];
    let mut start_counts = vec![0u64; n_acts];
    let mut end_counts = vec![0u64; n_acts];

    if n == 0 {
        let d = PyDict::new(py);
        let s = PyDict::new(py);
        let e = PyDict::new(py);
        return Ok(PyTuple::new(py, &[d.into_any(), s.into_any(), e.into_any()])?);
    }

    let order = build_order(cases, ts);

    let first = order[0] as usize;
    let mut prev_case = cases[first];
    let mut prev_act = acts[first] as usize;
    let mut prev_ts = ts[first];
    start_counts[prev_act] += 1;

    for &idx in &order[1..] {
        let idx = idx as usize;
        let cur_case = cases[idx];
        let cur_act = acts[idx] as usize;
        let cur_ts = ts[idx];

        if cur_case == prev_case {
            let dur_secs = (cur_ts - prev_ts) as f64 / 1_000_000_000.0;
            edge_durations[prev_act * n_acts + cur_act].push(dur_secs);
        } else {
            end_counts[prev_act] += 1;
            start_counts[cur_act] += 1;
        }
        prev_case = cur_case;
        prev_act = cur_act;
        prev_ts = cur_ts;
    }
    end_counts[prev_act] += 1;

    let dfg_dict = PyDict::new(py);
    for from_id in 0..n_acts {
        for to_id in 0..n_acts {
            let durs = &mut edge_durations[from_id * n_acts + to_id];
            if durs.is_empty() {
                continue;
            }
            let sum: f64 = durs.iter().sum();
            let mean = sum / durs.len() as f64;
            let stats = PyDict::new(py);
            stats.set_item("mean", mean)?;
            let key = PyTuple::new(py, &[&act_labels[from_id], &act_labels[to_id]])?;
            dfg_dict.set_item(key, stats)?;
        }
    }

    let sa_dict = PyDict::new(py);
    for (i, &c) in start_counts.iter().enumerate() {
        if c > 0 { sa_dict.set_item(&act_labels[i], c)?; }
    }
    let ea_dict = PyDict::new(py);
    for (i, &c) in end_counts.iter().enumerate() {
        if c > 0 { ea_dict.set_item(&act_labels[i], c)?; }
    }

    Ok(PyTuple::new(py, &[dfg_dict.into_any(), sa_dict.into_any(), ea_dict.into_any()])?)
}

// ── Variant analysis ────────────────────────────────────────────────

/// Group traces into variants with frequency and duration statistics.
/// Returns a list of dicts sorted by descending frequency.
#[pyfunction]
fn analyze_variants<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyList>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();

    if n == 0 {
        return Ok(PyList::empty(py));
    }

    let order = build_order(cases, ts);

    let mut variant_map: FxHashMap<Vec<u16>, (u32, Vec<f64>)> = FxHashMap::default();
    let mut case_acts: Vec<u16> = Vec::new();
    let mut case_start_ts: i64 = 0;
    let mut case_end_ts: i64 = 0;
    let mut prev_case: i32 = -1;

    let mut flush_case =
        |case_acts: &mut Vec<u16>, case_start_ts: i64, case_end_ts: i64,
         variant_map: &mut FxHashMap<Vec<u16>, (u32, Vec<f64>)>| {
            if case_acts.is_empty() { return; }
            let dur_secs = (case_end_ts - case_start_ts) as f64 / 1_000_000_000.0;
            let key = case_acts.clone();
            let entry = variant_map.entry(key).or_insert_with(|| (0, Vec::new()));
            entry.0 += 1;
            entry.1.push(dur_secs);
            case_acts.clear();
        };

    for &idx in &order {
        let idx = idx as usize;
        let cur_case = cases[idx];
        let cur_act = acts[idx] as u16;
        let cur_ts = ts[idx];

        if cur_case != prev_case {
            flush_case(&mut case_acts, case_start_ts, case_end_ts, &mut variant_map);
            case_start_ts = cur_ts;
            prev_case = cur_case;
        }
        case_acts.push(cur_act);
        case_end_ts = cur_ts;
    }
    flush_case(&mut case_acts, case_start_ts, case_end_ts, &mut variant_map);

    let total_cases: u32 = variant_map.values().map(|(f, _)| f).sum();
    let mut variants: Vec<(Vec<u16>, u32, Vec<f64>)> = variant_map
        .into_iter().map(|(k, (f, d))| (k, f, d)).collect();
    // Most frequent first; ties by the activity sequence, compared label by
    // label, which is the order VariantAnalysisService's pandas path gives
    // (groupby on the sequence, then a stable sort on frequency).
    variants.sort_by(|a, b| {
        b.1.cmp(&a.1).then_with(|| {
            let la = a.0.iter().map(|&c| act_labels[c as usize].as_str());
            let lb = b.0.iter().map(|&c| act_labels[c as usize].as_str());
            la.cmp(lb)
        })
    });

    let result = PyList::empty(py);
    for (idx, (act_seq, freq, durations)) in variants.iter().enumerate() {
        let dict = PyDict::new(py);
        let activities: Vec<&str> = act_seq.iter().map(|&c| act_labels[c as usize].as_str()).collect();
        dict.set_item("activities", activities)?;
        dict.set_item("frequency", *freq)?;
        dict.set_item("percentage",
            if total_cases > 0 { (*freq as f64 / total_cases as f64) * 100.0 } else { 0.0 }
        )?;
        dict.set_item("id", idx + 1)?;

        if durations.is_empty() {
            dict.set_item("avg_duration", py.None())?;
            dict.set_item("min_duration", py.None())?;
            dict.set_item("max_duration", py.None())?;
        } else {
            let sum: f64 = durations.iter().sum();
            dict.set_item("avg_duration", sum / durations.len() as f64)?;
            dict.set_item("min_duration", durations.iter().cloned().fold(f64::INFINITY, f64::min))?;
            dict.set_item("max_duration", durations.iter().cloned().fold(f64::NEG_INFINITY, f64::max))?;
        }
        result.append(dict)?;
    }
    Ok(result)
}

// ── Edge durations ──────────────────────────────────────────────────

/// Compute per-edge avg and median durations (seconds).
/// Replaces the iterrows()-based Python implementation.
#[pyfunction]
fn compute_edge_durations<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    let result = PyDict::new(py);
    if n == 0 { return Ok(result); }

    let order = build_order(cases, ts);
    let mut edge_durs: Vec<Vec<f64>> = vec![Vec::new(); n_acts * n_acts];

    let first = order[0] as usize;
    let mut prev_case = cases[first];
    let mut prev_act = acts[first] as usize;
    let mut prev_ts = ts[first];

    for &idx in &order[1..] {
        let idx = idx as usize;
        let cur_case = cases[idx];
        let cur_act = acts[idx] as usize;
        let cur_ts = ts[idx];
        if cur_case == prev_case {
            let dur = (cur_ts - prev_ts) as f64 / 1_000_000_000.0;
            edge_durs[prev_act * n_acts + cur_act].push(dur);
        }
        prev_case = cur_case;
        prev_act = cur_act;
        prev_ts = cur_ts;
    }

    for from_id in 0..n_acts {
        for to_id in 0..n_acts {
            let durs = &mut edge_durs[from_id * n_acts + to_id];
            if durs.is_empty() { continue; }
            let sum: f64 = durs.iter().sum();
            let avg = sum / durs.len() as f64;
            let med = median_sorted(durs);
            let stats = PyDict::new(py);
            stats.set_item("avg", avg)?;
            stats.set_item("median", med)?;
            let key = PyTuple::new(py, &[&act_labels[from_id], &act_labels[to_id]])?;
            result.set_item(key, stats)?;
        }
    }
    Ok(result)
}

// ── Eventually-Follows Graph ────────────────────────────────────────

/// Compute all eventually-follows pairs with occurrence counts.
/// Uses right-to-left suffix counting per case.
#[pyfunction]
fn compute_efg<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    let result = PyDict::new(py);
    if n == 0 { return Ok(result); }

    let order = build_order(cases, ts);
    let mut efg_counts: Vec<u64> = vec![0; n_acts * n_acts];
    let mut suffix = vec![0u64; n_acts];

    let mut trace_start: usize = 0;
    let mut cur_case = cases[order[0] as usize];

    for i in 0..=order.len() {
        let new_case = if i < order.len() { cases[order[i] as usize] != cur_case } else { true };
        if new_case {
            suffix.iter_mut().for_each(|x| *x = 0);
            for j in (trace_start..i).rev() {
                let act = acts[order[j] as usize] as usize;
                for b in 0..n_acts {
                    if suffix[b] > 0 { efg_counts[act * n_acts + b] += suffix[b]; }
                }
                suffix[act] += 1;
            }
            if i < order.len() { trace_start = i; cur_case = cases[order[i] as usize]; }
        }
    }

    for a in 0..n_acts {
        for b in 0..n_acts {
            let c = efg_counts[a * n_acts + b];
            if c > 0 {
                let key = PyTuple::new(py, &[&act_labels[a], &act_labels[b]])?;
                result.set_item(key, c)?;
            }
        }
    }
    Ok(result)
}

// ── Token-based replay fitness ──────────────────────────────────────

/// Recursively enable a transition by firing silent transitions that
/// produce tokens into needed places. Backward search through the net
/// structure — efficient for Inductive Miner's tree-structured nets.
/// Every silent transition it fires is appended to `fired`.
#[allow(clippy::too_many_arguments)]
fn try_enable(
    needed_places: &[usize],
    marking: &mut [i32],
    transitions: &[(String, Vec<usize>, Vec<usize>)],
    place_producers: &[Vec<usize>],
    consumed: &mut i64,
    produced: &mut i64,
    visited: &mut [bool],
    fired: &mut Vec<usize>,
) -> bool {
    for &p in needed_places {
        if marking[p] > 0 { continue; }
        let mut resolved = false;
        for &si in &place_producers[p] {
            if visited[si] { continue; }
            visited[si] = true;
            let sinp = &transitions[si].1;
            let sout = &transitions[si].2;
            if try_enable(sinp, marking, transitions, place_producers, consumed, produced, visited, fired) {
                for &sp in sinp { marking[sp] -= 1; *consumed += 1; }
                for &sp in sout { marking[sp] += 1; *produced += 1; }
                fired.push(si);
                if marking[p] > 0 { resolved = true; break; }
            }
        }
        if !resolved { return false; }
    }
    needed_places.iter().all(|&p| marking[p] > 0)
}

/// Replay one trace the way token_replay_fitness does and return
/// (missing, consumed, remaining, produced, problem transitions, fired
/// transitions), with pm4py's accounting: the initial marking counts as
/// produced, the final marking as consumed, a final-marking place left
/// empty as missing, and every other token left over as remaining.
fn replay_trace(
    trace: &[String],
    transitions: &[(String, Vec<usize>, Vec<usize>)],
    label_to_trans: &FxHashMap<&str, Vec<usize>>,
    place_producers: &[Vec<usize>],
    marking: &mut [i32],
    visited: &mut [bool],
    im_places: &[usize],
    fm_places: &[usize],
) -> (i64, i64, i64, i64, Vec<usize>, Vec<usize>) {
    marking.iter_mut().for_each(|x| *x = 0);
    for &p in im_places { marking[p] += 1; }
    let mut missing: i64 = 0;
    let mut consumed: i64 = 0;
    let mut produced: i64 = im_places.len() as i64;
    let mut problems: Vec<usize> = Vec::new();
    let mut fired: Vec<usize> = Vec::new();

    for activity in trace {
        let Some(trans_ids) = label_to_trans.get(activity.as_str()) else { continue };
        let mut chosen = trans_ids[0];
        let mut is_enabled = false;

        // A labelled transition that is enabled as the marking stands.
        for &tid in trans_ids {
            if transitions[tid].1.iter().all(|&p| marking[p] > 0) {
                chosen = tid; is_enabled = true; break;
            }
        }
        // Otherwise try to enable one through silent transitions.
        if !is_enabled {
            for &tid in trans_ids {
                visited.iter_mut().for_each(|x| *x = false);
                if try_enable(&transitions[tid].1, marking, transitions, place_producers,
                              &mut consumed, &mut produced, visited, &mut fired) {
                    chosen = tid; is_enabled = true; break;
                }
            }
        }

        let (_, ref inp, ref out) = transitions[chosen];
        if !is_enabled {
            for &p in inp { if marking[p] <= 0 { missing += 1; marking[p] += 1; } }
            problems.push(chosen);
        }
        for &p in inp { marking[p] -= 1; consumed += 1; }
        for &p in out { marking[p] += 1; produced += 1; }
        fired.push(chosen);
    }

    // Route tokens toward the final marking through silent transitions.
    visited.iter_mut().for_each(|x| *x = false);
    try_enable(fm_places, marking, transitions, place_producers,
               &mut consumed, &mut produced, visited, &mut fired);

    let mut remaining: i64 = 0;
    for (p, &tokens) in marking.iter().enumerate() {
        if tokens > 0 {
            let expected = fm_places.iter().filter(|&&f| f == p).count() as i32;
            let leftover = tokens - expected;
            if leftover > 0 { remaining += leftover as i64; }
        }
    }
    for &p in fm_places {
        if marking[p] <= 0 { missing += 1; }
    }
    consumed += fm_places.len() as i64;
    (missing, consumed, remaining, produced, problems, fired)
}

/// pm4py's trace fitness: 0.5 (1 - missing/consumed) + 0.5 (1 - remaining/produced).
fn trace_fitness(missing: i64, consumed: i64, remaining: i64, produced: i64) -> f64 {
    if consumed > 0 && produced > 0 {
        0.5 * (1.0 - missing as f64 / consumed as f64)
            + 0.5 * (1.0 - remaining as f64 / produced as f64)
    } else {
        1.0
    }
}

/// Token-based replay with silent transition support.
///
/// Accepts:
///   traces       – list[list[str]] activity sequences per case
///   transitions  – list[(label, input_place_ids, output_place_ids)]
///                  label="" for silent/tau transitions
///   n_places     – total places in the net
///   im_places    – initial marking place ids
///   fm_places    – final marking place ids
#[pyfunction]
fn token_replay_fitness<'py>(
    py: Python<'py>,
    traces: Vec<Vec<String>>,
    transitions: Vec<(String, Vec<usize>, Vec<usize>)>,
    n_places: usize,
    im_places: Vec<usize>,
    fm_places: Vec<usize>,
) -> PyResult<Bound<'py, PyDict>> {
    let n_trans = transitions.len();

    let mut label_to_trans: FxHashMap<&str, Vec<usize>> = FxHashMap::default();
    let mut silent_trans: Vec<usize> = Vec::new();
    for (i, (label, _, _)) in transitions.iter().enumerate() {
        if label.is_empty() { silent_trans.push(i); }
        else { label_to_trans.entry(label.as_str()).or_default().push(i); }
    }

    let mut place_producers: Vec<Vec<usize>> = vec![Vec::new(); n_places];
    for &si in &silent_trans {
        for &p in &transitions[si].2 { place_producers[p].push(si); }
    }

    let total_cases = traces.len();
    let per_trace = PyList::empty(py);
    let mut fitness_sum = 0.0;
    let mut conformant = 0u64;
    let mut marking = vec![0i32; n_places];
    let mut visited = vec![false; n_trans];

    for trace in &traces {
        let (missing, consumed, remaining, produced, problems, _fired) = replay_trace(
            trace, &transitions, &label_to_trans, &place_producers,
            &mut marking, &mut visited, &im_places, &fm_places,
        );
        let fitness = trace_fitness(missing, consumed, remaining, produced);
        let is_fit = missing == 0 && remaining == 0;
        if is_fit { conformant += 1; }
        fitness_sum += fitness;

        let d = PyDict::new(py);
        d.set_item("missing_tokens", missing)?;
        d.set_item("remaining_tokens", remaining)?;
        d.set_item("consumed_tokens", consumed)?;
        d.set_item("produced_tokens", produced)?;
        d.set_item("trace_is_fit", is_fit)?;
        d.set_item("trace_fitness", fitness)?;
        // Labels of the transitions fired without enough tokens, which
        // pm4py reports as Transition objects; the deviation list reads it.
        let probs = PyList::empty(py);
        for &t in &problems { probs.append(&transitions[t].0)?; }
        d.set_item("transitions_with_problems", probs)?;
        per_trace.append(d)?;
    }

    let avg_fitness = if total_cases > 0 { fitness_sum / total_cases as f64 } else { 0.0 };
    let result = PyDict::new(py);
    result.set_item("average_trace_fitness", avg_fitness)?;
    result.set_item("conformant_cases", conformant)?;
    result.set_item("total_cases", total_cases)?;
    result.set_item("per_trace", per_trace)?;
    Ok(result)
}

// ── Activity durations ──────────────────────────────────────────────

/// Per-activity avg and median time from the previous event in the same
/// case to the activity (seconds), the measure the Bottlenecks page uses
/// (A-202): with one timestamp per event, the wait for the step plus the
/// work on it. An activity that only ever starts a case has no entry.
/// Returns dict[str → {"avg": float, "median": float}].
#[pyfunction]
fn compute_activity_durations<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    let result = PyDict::new(py);
    if n == 0 { return Ok(result); }

    let order = build_order(cases, ts);
    let mut act_durs: Vec<Vec<f64>> = vec![Vec::new(); n_acts];

    let first = order[0] as usize;
    let mut prev_case = cases[first];
    let mut prev_ts = ts[first];

    for &idx in &order[1..] {
        let idx = idx as usize;
        let cur_case = cases[idx];
        let cur_ts = ts[idx];
        if cur_case == prev_case {
            let dur = (cur_ts - prev_ts) as f64 / 1_000_000_000.0;
            act_durs[acts[idx] as usize].push(dur);
        }
        prev_case = cur_case;
        prev_ts = cur_ts;
    }

    for (i, durs) in act_durs.iter_mut().enumerate() {
        if durs.is_empty() { continue; }
        let sum: f64 = durs.iter().sum();
        let avg = sum / durs.len() as f64;
        let med = median_sorted(durs);
        let stats = PyDict::new(py);
        stats.set_item("avg", avg)?;
        stats.set_item("median", med)?;
        result.set_item(&act_labels[i], stats)?;
    }
    Ok(result)
}

// ── Precision (ETC) ─────────────────────────────────────────────────

/// ETC precision (Muñoz-Gama & Carmona).
///
/// For each unique prefix observed in the log:
///   1. Replay it through the net to reach a marking
///   2. Find which activities are enabled at that marking
///   3. Find which activities actually follow this prefix in the log
///   4. escaping_edges = enabled − actually_followed
///   5. precision = 1 − Σ(escaping) / Σ(enabled)
///
/// Returns a float in [0, 1].
#[pyfunction]
fn compute_precision_etc(
    traces: Vec<Vec<String>>,
    transitions: Vec<(String, Vec<usize>, Vec<usize>)>,
    n_places: usize,
    im_places: Vec<usize>,
    _fm_places: Vec<usize>,
) -> PyResult<f64> {
    let n_trans = transitions.len();

    let mut label_to_trans: FxHashMap<&str, Vec<usize>> = FxHashMap::default();
    let mut silent_trans: Vec<usize> = Vec::new();
    for (i, (label, _, _)) in transitions.iter().enumerate() {
        if label.is_empty() { silent_trans.push(i); }
        else { label_to_trans.entry(label.as_str()).or_default().push(i); }
    }

    let mut place_producers: Vec<Vec<usize>> = vec![Vec::new(); n_places];
    for &si in &silent_trans {
        for &p in &transitions[si].2 { place_producers[p].push(si); }
    }

    let all_labels: Vec<&str> = label_to_trans.keys().copied().collect();

    // Build unique prefixes → (count, set of follower activities)
    // prefix is a Vec<&str>, followers is a set of activity strings
    let mut prefix_data: FxHashMap<Vec<&str>, (u64, Vec<bool>)> = FxHashMap::default();
    let n_labels = all_labels.len();
    let label_idx: FxHashMap<&str, usize> = all_labels.iter().enumerate().map(|(i, &l)| (l, i)).collect();

    for trace in &traces {
        for prefix_len in 0..trace.len() {
            let prefix: Vec<&str> = trace[..prefix_len].iter().map(|s| s.as_str()).collect();
            let follower = trace[prefix_len].as_str();

            let entry = prefix_data.entry(prefix).or_insert_with(|| (0, vec![false; n_labels]));
            entry.0 += 1;
            if let Some(&idx) = label_idx.get(follower) {
                entry.1[idx] = true;
            }
        }
    }

    // Also handle the empty prefix (initial marking)
    let n_traces = traces.len() as u64;

    let mut sum_at: f64 = 0.0;
    let mut sum_ee: f64 = 0.0;
    let mut marking = vec![0i32; n_places];
    let mut visited = vec![false; n_trans];

    for (prefix, (count, followers)) in &prefix_data {
        // Replay prefix to reach a marking
        marking.iter_mut().for_each(|x| *x = 0);
        for &p in &im_places { marking[p] = 1; }

        let mut fit = true;
        for &act in prefix {
            if let Some(trans_ids) = label_to_trans.get(act) {
                let mut chosen = trans_ids[0];
                let mut is_enabled = false;
                for &tid in trans_ids {
                    if transitions[tid].1.iter().all(|&p| marking[p] > 0) {
                        chosen = tid; is_enabled = true; break;
                    }
                }
                if !is_enabled {
                    let mut dc = 0i64;
                    let mut dp = 0i64;
                    for &tid in trans_ids {
                        visited.iter_mut().for_each(|x| *x = false);
                        let mut fired = Vec::new();
                        if try_enable(&transitions[tid].1, &mut marking, &transitions,
                                      &place_producers, &mut dc, &mut dp, &mut visited, &mut fired) {
                            chosen = tid; is_enabled = true; break;
                        }
                    }
                }
                if !is_enabled {
                    fit = false;
                    break;
                }
                for &p in &transitions[chosen].1 { marking[p] -= 1; }
                for &p in &transitions[chosen].2 { marking[p] += 1; }
            } else {
                fit = false;
                break;
            }
        }

        if !fit { continue; }

        // Find enabled activities at this marking
        let mut enabled = vec![false; n_labels];
        for (li, &label) in all_labels.iter().enumerate() {
            if let Some(trans_ids) = label_to_trans.get(label) {
                let mut can_fire = false;
                for &tid in trans_ids {
                    if transitions[tid].1.iter().all(|&p| marking[p] > 0) {
                        can_fire = true; break;
                    }
                }
                if !can_fire {
                    // Try via silent transitions on a test marking
                    for &tid in trans_ids {
                        visited.iter_mut().for_each(|x| *x = false);
                        let mut test_m = marking.clone();
                        let mut dc = 0i64;
                        let mut dp = 0i64;
                        let mut fired = Vec::new();
                        if try_enable(&transitions[tid].1, &mut test_m, &transitions,
                                      &place_producers, &mut dc, &mut dp, &mut visited, &mut fired) {
                            can_fire = true; break;
                        }
                    }
                }
                enabled[li] = can_fire;
            }
        }

        let n_enabled: u64 = enabled.iter().filter(|&&e| e).count() as u64;
        let n_escaping: u64 = enabled.iter().zip(followers.iter())
            .filter(|(&en, &followed)| en && !followed).count() as u64;

        let c = *count as f64;
        sum_at += c * n_enabled as f64;
        sum_ee += c * n_escaping as f64;
    }

    Ok(if sum_at > 0.0 { 1.0 - sum_ee / sum_at } else { 1.0 })
}

// ── Heuristic Miner statistics ──────────────────────────────────────

/// The log statistics pm4py's Heuristics Miner reads from a DataFrame
/// (algo/discovery/heuristics/variants/classic.py, apply_heu_pandas), in
/// one pass over the cases:
///
///   dfg                   (a, b) directly-follows counts
///   dfg_window_2          (a, c) counts of c two events after a
///   freq_triples          (a, b, c) counts of three consecutive events
///   start_activities      first activity of each case, first-seen order
///   end_activities        last activity of each case, first-seen order
///   activities_occurrences events per activity
///
/// The wrapper hands these to pm4py's own HeuristicsNet and Petri-net
/// converter, so the accelerated net is pm4py's net (A-011). The simplified
/// net this function used to build in Rust had no split and join
/// semantics and gave a different map (9 edges against 13 on sepsis).
#[pyfunction]
fn heuristics_statistics<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n_acts = act_labels.len();
    let order = build_order(cases, ts);

    let mut dfg = vec![0u64; n_acts * n_acts];
    let mut win2 = vec![0u64; n_acts * n_acts];
    let mut triples: FxHashMap<(usize, usize, usize), u64> = FxHashMap::default();
    let mut occurrences = vec![0u64; n_acts];
    let mut start_counts = vec![0u64; n_acts];
    let mut end_counts = vec![0u64; n_acts];
    let mut start_order: Vec<usize> = Vec::new();
    let mut end_order: Vec<usize> = Vec::new();

    let mut i = 0usize;
    while i < order.len() {
        let case = cases[order[i] as usize];
        let mut j = i;
        while j < order.len() && cases[order[j] as usize] == case { j += 1; }
        let seq: Vec<usize> = order[i..j].iter().map(|&k| acts[k as usize] as usize).collect();
        for (k, &a) in seq.iter().enumerate() {
            occurrences[a] += 1;
            if k + 1 < seq.len() { dfg[a * n_acts + seq[k + 1]] += 1; }
            if k + 2 < seq.len() {
                win2[a * n_acts + seq[k + 2]] += 1;
                *triples.entry((a, seq[k + 1], seq[k + 2])).or_insert(0) += 1;
            }
        }
        let first = seq[0];
        if start_counts[first] == 0 { start_order.push(first); }
        start_counts[first] += 1;
        let last = seq[seq.len() - 1];
        if end_counts[last] == 0 { end_order.push(last); }
        end_counts[last] += 1;
        i = j;
    }

    let pair_dict = |m: &Vec<u64>| -> PyResult<Bound<'py, PyDict>> {
        let d = PyDict::new(py);
        for a in 0..n_acts {
            for b in 0..n_acts {
                let c = m[a * n_acts + b];
                if c > 0 {
                    d.set_item(PyTuple::new(py, &[&act_labels[a], &act_labels[b]])?, c)?;
                }
            }
        }
        Ok(d)
    };

    let result = PyDict::new(py);
    result.set_item("dfg", pair_dict(&dfg)?)?;
    result.set_item("dfg_window_2", pair_dict(&win2)?)?;

    let mut triple_list: Vec<(&(usize, usize, usize), &u64)> = triples.iter().collect();
    triple_list.sort();
    let tri = PyDict::new(py);
    for (&(a, b, c), &n) in triple_list {
        tri.set_item(PyTuple::new(py, &[&act_labels[a], &act_labels[b], &act_labels[c]])?, n)?;
    }
    result.set_item("freq_triples", tri)?;

    let sa = PyDict::new(py);
    for &a in &start_order { sa.set_item(&act_labels[a], start_counts[a])?; }
    result.set_item("start_activities", sa)?;
    let ea = PyDict::new(py);
    for &a in &end_order { ea.set_item(&act_labels[a], end_counts[a])?; }
    result.set_item("end_activities", ea)?;
    let occ = PyDict::new(py);
    for a in 0..n_acts {
        if occurrences[a] > 0 { occ.set_item(&act_labels[a], occurrences[a])?; }
    }
    result.set_item("activities_occurrences", occ)?;
    Ok(result)
}

// ── Temporal profile ────────────────────────────────────────────────

/// Compute mean/stdev of time between every eventually-follows pair
/// and flag deviations at zeta=2.0.
///
/// Two-pass algorithm:
///   Pass 1: accumulate per-pair (count, sum_dt, sum_dt²) using the
///           running-seen trick (O(N·k) per case).
///   Pass 2: walk each case again, flag pairs where z-score > zeta.
///
/// Mirrors the pandas implementation in mining/performance.py step for
/// step, including its orders: within a case, earlier activities are
/// visited in the order they first occurred; profiles are listed in the
/// order each pair first occurred; on a tie between the oldest and the
/// newest prior occurrence the oldest wins (Python's max keeps the first).
///
/// Returns dict with "profiles" and "deviations" lists. A deviation's
/// "case_code" is the case's category code; the wrapper maps it to the id.
#[pyfunction]
fn compute_temporal_profile<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n_acts = act_labels.len();

    let order = build_order(cases, ts);

    // Per-case event lists (activity, seconds), in case order.
    let mut case_events: Vec<Vec<(usize, f64)>> = Vec::new();
    let mut case_ids: Vec<i32> = Vec::new();
    let mut prev_case: Option<i32> = None;
    for &idx in &order {
        let idx = idx as usize;
        let c = cases[idx];
        if prev_case != Some(c) {
            case_events.push(Vec::new());
            case_ids.push(c);
            prev_case = Some(c);
        }
        case_events.last_mut().unwrap().push((acts[idx] as usize, ts[idx] as f64 / 1_000_000_000.0));
    }

    // Pass 1. Per-pair accumulators [count, sum_dt, sum_dt2] and the order in
    // which each pair first occurred.
    let mut pp_count = vec![0u64; n_acts * n_acts];
    let mut pp_sum = vec![0.0f64; n_acts * n_acts];
    let mut pp_sum2 = vec![0.0f64; n_acts * n_acts];
    let mut pair_order: Vec<usize> = Vec::new();
    let mut seen_cnt = vec![0u64; n_acts];
    let mut seen_sum = vec![0.0f64; n_acts];
    let mut seen_sum2 = vec![0.0f64; n_acts];
    let mut seen_list: Vec<usize> = Vec::new();

    for events in &case_events {
        for &a in &seen_list {
            seen_cnt[a] = 0;
            seen_sum[a] = 0.0;
            seen_sum2[a] = 0.0;
        }
        seen_list.clear();
        for &(b, tb) in events {
            for &a in &seen_list {
                let cnt = seen_cnt[a];
                let s = seen_sum[a];
                let s2 = seen_sum2[a];
                let sum_dt = cnt as f64 * tb - s;
                let sum_dt2 = cnt as f64 * tb * tb - 2.0 * tb * s + s2;
                let idx = a * n_acts + b;
                if pp_count[idx] == 0 { pair_order.push(idx); }
                pp_count[idx] += cnt;
                pp_sum[idx] += sum_dt;
                pp_sum2[idx] += sum_dt2;
            }
            if seen_cnt[b] == 0 { seen_list.push(b); }
            seen_cnt[b] += 1;
            seen_sum[b] += tb;
            seen_sum2[b] += tb * tb;
        }
    }

    // Profiles (mean, sample stdev).
    let mut means = vec![f64::NAN; n_acts * n_acts];
    let mut stdevs = vec![0.0f64; n_acts * n_acts];
    let profiles = PyList::empty(py);
    for &idx in &pair_order {
        let cnt = pp_count[idx];
        let mean = pp_sum[idx] / cnt as f64;
        let stdev = if cnt > 1 {
            let var = (pp_sum2[idx] - cnt as f64 * mean * mean) / (cnt - 1) as f64;
            var.max(0.0).sqrt()
        } else { 0.0 };
        means[idx] = mean;
        stdevs[idx] = stdev;

        let d = PyDict::new(py);
        d.set_item("source", &act_labels[idx / n_acts])?;
        d.set_item("target", &act_labels[idx % n_acts])?;
        d.set_item("mean", mean)?;
        d.set_item("stdev", stdev)?;
        profiles.append(d)?;
    }

    // Pass 2: flag the first deviation per (case, pair).
    let zeta = 2.0f64;
    let deviations = PyList::empty(py);
    let mut seen_first = vec![0.0f64; n_acts];
    let mut seen_last = vec![0.0f64; n_acts];
    let mut flagged = vec![false; n_acts * n_acts];
    let mut flagged_list: Vec<usize> = Vec::new();

    for (ci, events) in case_events.iter().enumerate() {
        for &pair in &flagged_list { flagged[pair] = false; }
        flagged_list.clear();
        seen_list.clear();

        for &(b, tb) in events {
            for &a in &seen_list {
                let pair = a * n_acts + b;
                if flagged[pair] { continue; }
                let mean = means[pair];
                if mean.is_nan() { continue; }
                let sd = stdevs[pair];
                if sd == 0.0 { continue; }

                let d_old = tb - seen_first[a];
                let d_new = tb - seen_last[a];
                let z_old = (d_old - mean).abs() / sd;
                let z_new = (d_new - mean).abs() / sd;
                let (delta, z) = if z_new > z_old { (d_new, z_new) } else { (d_old, z_old) };

                if z > zeta {
                    let d = PyDict::new(py);
                    d.set_item("case_code", case_ids[ci])?;
                    let pair_list = PyList::empty(py);
                    pair_list.append(&act_labels[a])?;
                    pair_list.append(&act_labels[b])?;
                    d.set_item("activity_pair", pair_list)?;
                    d.set_item("expected", mean)?;
                    d.set_item("actual", delta)?;
                    d.set_item("is_deviation", true)?;
                    deviations.append(d)?;
                    flagged[pair] = true;
                    flagged_list.push(pair);
                }
            }
            if !seen_list.contains(&b) {
                seen_list.push(b);
                seen_first[b] = tb;
            }
            seen_last[b] = tb;
        }
    }

    let result = PyDict::new(py);
    result.set_item("profiles", profiles)?;
    result.set_item("deviations", deviations)?;
    Ok(result)
}

// ── Bottleneck analysis ─────────────────────────────────────────────

/// Compute per-activity duration stats and per-edge waiting times.
/// Returns dict with "bottlenecks" and "waiting_times" lists.
#[pyfunction]
fn compute_bottlenecks<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    let order = build_order(cases, ts);

    // Collect per-activity durations and per-edge durations
    let mut act_durs: Vec<Vec<f64>> = vec![Vec::new(); n_acts];
    let mut edge_durs: Vec<Vec<f64>> = vec![Vec::new(); n_acts * n_acts];
    // Edges in the order they first occur, like the pandas path's dict.
    let mut edge_order: Vec<usize> = Vec::new();

    if n > 0 {
        let first = order[0] as usize;
        let mut prev_case = cases[first];
        let mut prev_act = acts[first] as usize;
        let mut prev_ts = ts[first];

        for &idx in &order[1..] {
            let idx = idx as usize;
            let cur_case = cases[idx];
            let cur_act = acts[idx] as usize;
            let cur_ts = ts[idx];
            if cur_case == prev_case {
                let dur = (cur_ts - prev_ts) as f64 / 1_000_000_000.0;
                act_durs[prev_act].push(dur);
                let e = prev_act * n_acts + cur_act;
                if edge_durs[e].is_empty() { edge_order.push(e); }
                edge_durs[e].push(dur);
            }
            prev_case = cur_case;
            prev_act = cur_act;
            prev_ts = cur_ts;
        }
    }

    // Build activity stats. p95_act is each activity's own 95th-percentile
    // duration (for DBSM scoring on the Python side — lets it skip rebuilding
    // a per-event `valid` frame).
    let mut activity_stats: Vec<(usize, f64, f64, f64, usize)> = Vec::new(); // (act, avg, median, p95, freq)
    for i in 0..n_acts {
        let durs = &mut act_durs[i];
        if durs.is_empty() { continue; }
        let sum: f64 = durs.iter().sum();
        let avg = sum / durs.len() as f64;
        let med = median_sorted(durs); // sorts durs ascending
        let p95_act = percentile_sorted(durs, 95.0);
        activity_stats.push((i, avg, med, p95_act, durs.len()));
    }

    // Compute percentiles for bottleneck classification
    let freq_total: usize = activity_stats.iter().map(|s| s.4).sum();
    let freq_threshold = (freq_total as f64 * 0.005).max(5.0) as usize;
    let mut repr_avgs: Vec<f64> = activity_stats.iter()
        .filter(|s| s.4 >= freq_threshold)
        .map(|s| s.1).collect();
    if repr_avgs.is_empty() {
        repr_avgs = activity_stats.iter().map(|s| s.1).collect();
    }
    repr_avgs.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap());
    // Linear interpolation, like numpy.percentile in BottleneckService
    // (A-012). Rounding to the nearest rank put p75..p95 on the slowest
    // activity itself whenever there were few activities, so the planted
    // bottleneck never cleared its own threshold and came out "low".
    let p75 = percentile_sorted(&repr_avgs, 75.0);
    let p90 = percentile_sorted(&repr_avgs, 90.0);
    let p95 = percentile_sorted(&repr_avgs, 95.0);

    let bottlenecks = PyList::empty(py);
    // Sort: bottlenecks first (by dur desc), then non-bottlenecks
    let mut sorted_stats = activity_stats.clone();
    sorted_stats.sort_by(|a, b| {
        let a_bn = a.4 >= freq_threshold && a.1 > p75;
        let b_bn = b.4 >= freq_threshold && b.1 > p75;
        b_bn.cmp(&a_bn).then(b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal))
    });

    for &(act, avg, med, p95_act, freq) in &sorted_stats {
        let (severity, is_bn) = if freq < freq_threshold {
            ("low", false)
        } else if avg > p95 { ("critical", true) }
        else if avg > p90 { ("high", true) }
        else if avg > p75 { ("medium", true) }
        else { ("low", false) };

        let d = PyDict::new(py);
        d.set_item("activity", &act_labels[act])?;
        d.set_item("avg_duration", avg)?;
        d.set_item("median_duration", med)?;
        d.set_item("p95_duration", p95_act)?;
        d.set_item("frequency", freq)?;
        d.set_item("is_bottleneck", is_bn)?;
        d.set_item("severity", severity)?;
        bottlenecks.append(d)?;
    }

    // Waiting times per edge
    let waiting_times = PyList::empty(py);
    let mut wt_list: Vec<(usize, usize, f64, f64, f64, usize)> = Vec::new();
    for &e in &edge_order {
        let durs = &mut edge_durs[e];
        let sum: f64 = durs.iter().sum();
        let avg = sum / durs.len() as f64;
        let med = median_sorted(durs);
        let max_val = durs.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
        wt_list.push((e / n_acts, e % n_acts, avg, med, max_val, durs.len()));
    }
    wt_list.sort_by(|a, b| b.2.partial_cmp(&a.2).unwrap_or(std::cmp::Ordering::Equal));

    for &(a, b, avg, med, max_val, freq) in &wt_list {
        let d = PyDict::new(py);
        d.set_item("source", &act_labels[a])?;
        d.set_item("target", &act_labels[b])?;
        d.set_item("avg_waiting", avg)?;
        d.set_item("median_waiting", med)?;
        d.set_item("max_waiting", max_val)?;
        d.set_item("frequency", freq)?;
        waiting_times.append(d)?;
    }

    let result = PyDict::new(py);
    result.set_item("bottlenecks", bottlenecks)?;
    result.set_item("waiting_times", waiting_times)?;
    Ok(result)
}

// ── Social Network Analysis ─────────────────────────────────────────

/// Compute SNA matrices: handover, working_together, or subcontracting.
///
/// Accepts resource codes (categorical-encoded like case/activity) plus
/// a network_type string. Every resource code must be >= 0; the Python
/// wrapper sends logs with missing resources to pm4py instead.
///
/// The weights are pm4py's (the Python fallback), so a matrix means the same
/// thing with and without the accelerator (A-010):
///   handover         consecutive (r1, r2) pairs / all consecutive pairs
///   working_together cases where r1 and r2 both worked / rows in the log
///                    (pm4py's DataFrame variant divides by the event count)
///   subcontracting   r1, r2, r1 runs (any r2, r1 included) / cases
///
/// Returns dict with "resources" (list[str]), "matrix" (list[list[float]]),
/// "network_type" (str).
#[pyfunction]
fn compute_sna<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    res_codes: PyReadonlyArray1<'py, i32>,
    res_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
    network_type: &str,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let _acts = act_codes.as_slice()?;
    let resources = res_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_res = res_labels.len();

    let order = build_order(cases, ts);
    let mut matrix = vec![0.0f64; n_res * n_res];

    match network_type {
        "handover" => {
            // Handover of work: consecutive resource pairs (including same-resource),
            // globally normalized. Matches pm4py's variant-weighted algorithm when
            // beta=0 (default): for each consecutive pair in each case, add 1.
            if n > 0 {
                let first = order[0] as usize;
                let mut prev_case = cases[first];
                let mut prev_res = resources[first] as usize;
                for &idx in &order[1..] {
                    let idx = idx as usize;
                    let cur_case = cases[idx];
                    let cur_res = resources[idx] as usize;
                    if cur_case == prev_case {
                        matrix[prev_res * n_res + cur_res] += 1.0;
                    }
                    prev_case = cur_case;
                    prev_res = cur_res;
                }
            }
            // Global normalization: divide every cell by total sum
            let total: f64 = matrix.iter().sum();
            if total > 0.0 {
                for v in matrix.iter_mut() { *v /= total; }
            }
        }
        "working_together" => {
            // Resources that work on the same case
            // For each case, find all unique resources, then increment
            // matrix[r1][r2] for each pair
            let mut case_start = 0usize;
            let mut cur_case = if n > 0 { cases[order[0] as usize] } else { -1 };
            let mut case_resources: Vec<bool> = vec![false; n_res];

            for i in 0..=order.len() {
                let new_case = if i < order.len() { cases[order[i] as usize] != cur_case } else { true };
                if new_case {
                    // Process case [case_start..i)
                    let active: Vec<usize> = (0..n_res).filter(|&r| case_resources[r]).collect();
                    for &r1 in &active {
                        for &r2 in &active {
                            if r1 != r2 {
                                matrix[r1 * n_res + r2] += 1.0;
                            }
                        }
                    }
                    case_resources.iter_mut().for_each(|x| *x = false);
                    if i < order.len() {
                        case_start = i;
                        cur_case = cases[order[i] as usize];
                    }
                }
                if i < order.len() {
                    case_resources[resources[order[i] as usize] as usize] = true;
                }
            }
            if n > 0 {
                let rows = n as f64;
                for v in matrix.iter_mut() { *v /= rows; }
            }
        }
        "subcontracting" => {
            // Subcontracting: A delegates to B then B hands back to A
            // Pattern: events by resource A, then B, then A again in same case
            if n > 1 {
                let first = order[0] as usize;
                let mut pp_case = cases[first];
                let mut pp_res = resources[first] as usize;

                if order.len() > 1 {
                    let second = order[1] as usize;
                    let mut p_case = cases[second];
                    let mut p_res = resources[second] as usize;

                    for &idx in &order[2..] {
                        let idx = idx as usize;
                        let cur_case = cases[idx];
                        let cur_res = resources[idx] as usize;
                        // Three events of one case with the pattern A, B, A.
                        // pm4py counts B == A too, on the diagonal.
                        if cur_case == p_case && p_case == pp_case && pp_res == cur_res {
                            matrix[pp_res * n_res + p_res] += 1.0;
                        }
                        pp_case = p_case;
                        pp_res = p_res;
                        p_case = cur_case;
                        p_res = cur_res;
                    }
                }
            }
            let mut n_cases = 0usize;
            let mut prev: Option<i32> = None;
            for &idx in &order {
                let c = cases[idx as usize];
                if prev != Some(c) { n_cases += 1; prev = Some(c); }
            }
            if n_cases > 0 {
                for v in matrix.iter_mut() { *v /= n_cases as f64; }
            }
        }
        _ => {}
    }

    // Build result
    let result = PyDict::new(py);
    let active_res: Vec<usize> = (0..n_res).filter(|&r| {
        (0..n_res).any(|c| matrix[r * n_res + c] > 0.0 || matrix[c * n_res + r] > 0.0)
    }).collect();

    let py_resources = PyList::empty(py);
    for &r in &active_res { py_resources.append(&res_labels[r])?; }
    result.set_item("resources", py_resources)?;

    let py_matrix = PyList::empty(py);
    for &r in &active_res {
        let row = PyList::empty(py);
        for &c in &active_res {
            row.append(matrix[r * n_res + c])?;
        }
        py_matrix.append(row)?;
    }
    result.set_item("matrix", py_matrix)?;
    result.set_item("network_type", network_type)?;

    Ok(result)
}

// ── Case overlap ────────────────────────────────────────────────────

/// Sweep-line case overlap: at each event, how many cases are active.
/// Returns list of overlap counts (one per event in temporal order).
#[pyfunction]
fn compute_case_overlap<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();

    if n == 0 {
        let result = PyDict::new(py);
        result.set_item("overlaps", PyList::empty(py))?;
        result.set_item("max_overlap", 0)?;
        result.set_item("avg_overlap", 0.0)?;
        return Ok(result);
    }

    // Find min/max timestamp per case
    let n_cases = cases.iter().copied().max().unwrap_or(0) as usize + 1;
    let mut case_min = vec![i64::MAX; n_cases];
    let mut case_max = vec![i64::MIN; n_cases];

    for i in 0..n {
        let c = cases[i] as usize;
        let t = ts[i];
        if t < case_min[c] { case_min[c] = t; }
        if t > case_max[c] { case_max[c] = t; }
    }

    // Collect valid case intervals in original case order
    let mut intervals: Vec<(i64, i64, usize)> = Vec::new(); // (start, end, case_idx)
    let mut case_order: Vec<usize> = Vec::new(); // preserves first-seen order
    // Build first-seen order from the data
    let mut seen = vec![false; n_cases];
    for i in 0..n {
        let c = cases[i] as usize;
        if !seen[c] && case_min[c] != i64::MAX {
            seen[c] = true;
            case_order.push(c);
        }
    }
    for &c in &case_order {
        intervals.push((case_min[c], case_max[c], c));
    }

    // pm4py (statistics/overlap/utils/compute.py) widens every case interval
    // by epsilon = 1e-5 s on both sides and counts, for each case, the widened
    // intervals that intersect its own, the case itself included. Two cases
    // therefore overlap when s_j < e_i + 2 eps and e_j > s_i - 2 eps, so cases
    // that only touch (one ends as the next starts) and zero-length cases
    // count. The strict test used here before dropped both (A-014).
    //
    // With the starts and ends sorted, the count for case i is
    //   #(s_j < e_i + 2 eps) - #(e_j <= s_i - 2 eps)
    // because every interval that ends before s_i also starts before e_i.
    const TWO_EPS_NS: i64 = 20_000;
    let n_intervals = intervals.len();
    let mut overlap_counts = vec![0i32; n_cases];

    let mut sorted_starts: Vec<i64> = intervals.iter().map(|&(s, _, _)| s).collect();
    let mut sorted_ends: Vec<i64> = intervals.iter().map(|&(_, e, _)| e).collect();
    sorted_starts.sort_unstable();
    sorted_ends.sort_unstable();

    for &(s, e, c) in &intervals {
        let starts_before_end = sorted_starts.partition_point(|&x| x < e + TWO_EPS_NS);
        let ended_before_start = sorted_ends.partition_point(|&x| x <= s - TWO_EPS_NS);
        let overlap = starts_before_end.saturating_sub(ended_before_start).min(n_intervals);
        overlap_counts[c] = overlap as i32;
    }

    let overlaps: Vec<i32> = case_order.iter().map(|&c| overlap_counts[c]).collect();

    let max_overlap = overlaps.iter().copied().max().unwrap_or(0);
    let avg_overlap = if overlaps.is_empty() { 0.0 }
                      else { overlaps.iter().map(|&x| x as f64).sum::<f64>() / overlaps.len() as f64 };

    let result = PyDict::new(py);
    let py_overlaps = PyList::empty(py);
    for &o in &overlaps { py_overlaps.append(o)?; }
    result.set_item("overlaps", py_overlaps)?;
    result.set_item("max_overlap", max_overlap)?;
    // Unrounded: the wrapper rounds with Python's round(), like the fallback.
    result.set_item("avg_overlap", avg_overlap)?;
    Ok(result)
}

// ── Generalization (TBR) ────────────────────────────────────────────

/// Generalization metric via token replay, as pm4py's
/// evaluation/generalization/variants/token_based.py computes it:
///   1 - (sum over the net's transitions of 1/sqrt(times fired)) / |T|
/// where a transition that never fired contributes 1, and silent
/// transitions count like any other (A-015: this used to average over the
/// labelled transitions that fired only, and gave a higher score).
#[pyfunction]
fn compute_generalization(
    traces: Vec<Vec<String>>,
    transitions: Vec<(String, Vec<usize>, Vec<usize>)>,
    n_places: usize,
    im_places: Vec<usize>,
    fm_places: Vec<usize>,
) -> PyResult<f64> {
    let n_trans = transitions.len();
    if n_trans == 0 {
        return Ok(1.0);
    }

    let mut label_to_trans: FxHashMap<&str, Vec<usize>> = FxHashMap::default();
    let mut silent_trans: Vec<usize> = Vec::new();
    for (i, (label, _, _)) in transitions.iter().enumerate() {
        if label.is_empty() { silent_trans.push(i); }
        else { label_to_trans.entry(label.as_str()).or_default().push(i); }
    }

    let mut place_producers: Vec<Vec<usize>> = vec![Vec::new(); n_places];
    for &si in &silent_trans {
        for &p in &transitions[si].2 { place_producers[p].push(si); }
    }

    // How many times each transition fires across all traces.
    let mut fire_count = vec![0u64; n_trans];
    let mut marking = vec![0i32; n_places];
    let mut visited = vec![false; n_trans];

    for trace in &traces {
        let (_, _, _, _, _, fired) = replay_trace(
            trace, &transitions, &label_to_trans, &place_producers,
            &mut marking, &mut visited, &im_places, &fm_places,
        );
        for t in fired { fire_count[t] += 1; }
    }

    let inv_sqrt_sum: f64 = fire_count.iter()
        .map(|&c| if c > 0 { 1.0 / (c as f64).sqrt() } else { 1.0 })
        .sum();
    Ok(1.0 - inv_sqrt_sum / n_trans as f64)
}

// ── Root cause analysis ─────────────────────────────────────────────

/// Fast case duration computation. Returns a dict mapping case_code → duration_seconds.
#[pyfunction]
fn compute_case_durations<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();

    let n_cases = if n > 0 { cases.iter().copied().max().unwrap_or(0) as usize + 1 } else { 0 };
    let mut case_min = vec![i64::MAX; n_cases];
    let mut case_max = vec![i64::MIN; n_cases];

    for i in 0..n {
        let c = cases[i] as usize;
        let t = ts[i];
        if t < case_min[c] { case_min[c] = t; }
        if t > case_max[c] { case_max[c] = t; }
    }

    let result = PyDict::new(py);
    for c in 0..n_cases {
        if case_min[c] == i64::MAX { continue; }
        let dur = (case_max[c] - case_min[c]) as f64 / 1_000_000_000.0;
        result.set_item(c as i32, dur)?;
    }
    Ok(result)
}

// ── XES parsing ─────────────────────────────────────────────────────

/// Fast XES parser using quick-xml. Returns three parallel lists:
/// (case_ids, activities, timestamps_iso) extracted from the XES XML.
#[pyfunction]
fn parse_xes<'py>(py: Python<'py>, xml_bytes: &[u8]) -> PyResult<Bound<'py, PyDict>> {
    use quick_xml::events::Event;
    use quick_xml::reader::Reader;

    let mut reader = Reader::from_reader(xml_bytes);
    reader.config_mut().trim_text(true);

    let mut case_ids: Vec<String> = Vec::new();
    let mut activities: Vec<String> = Vec::new();
    let mut timestamps: Vec<String> = Vec::new();

    let mut current_case_id = String::new();
    let mut in_trace = false;
    let mut in_event = false;
    let mut current_activity = String::new();
    let mut current_timestamp = String::new();

    let mut buf = Vec::new();

    loop {
        match reader.read_event_into(&mut buf) {
            Ok(Event::Start(e)) | Ok(Event::Empty(e)) => {
                let name = e.name();
                let local = name.as_ref();

                if local == b"trace" {
                    in_trace = true;
                    current_case_id.clear();
                } else if local == b"event" && in_trace {
                    in_event = true;
                    current_activity.clear();
                    current_timestamp.clear();
                } else if in_trace && !in_event && local == b"string" {
                    // Trace-level string attribute — look for concept:name
                    let mut key = String::new();
                    let mut val = String::new();
                    for attr in e.attributes().flatten() {
                        match attr.key.as_ref() {
                            b"key" => key = String::from_utf8_lossy(&attr.value).to_string(),
                            b"value" => val = String::from_utf8_lossy(&attr.value).to_string(),
                            _ => {}
                        }
                    }
                    if key == "concept:name" { current_case_id = val; }
                } else if in_event {
                    // Event-level attributes
                    let mut key = String::new();
                    let mut val = String::new();
                    for attr in e.attributes().flatten() {
                        match attr.key.as_ref() {
                            b"key" => key = String::from_utf8_lossy(&attr.value).to_string(),
                            b"value" => val = String::from_utf8_lossy(&attr.value).to_string(),
                            _ => {}
                        }
                    }
                    match local {
                        b"string" if key == "concept:name" => current_activity = val,
                        b"date" if key == "time:timestamp" => current_timestamp = val,
                        _ => {}
                    }
                }
            }
            Ok(Event::End(e)) => {
                let name = e.name();
                let local = name.as_ref();
                if local == b"event" && in_event {
                    in_event = false;
                    if !current_activity.is_empty() && !current_timestamp.is_empty() {
                        case_ids.push(current_case_id.clone());
                        activities.push(current_activity.clone());
                        timestamps.push(current_timestamp.clone());
                    }
                } else if local == b"trace" {
                    in_trace = false;
                }
            }
            Ok(Event::Eof) => break,
            Err(_) => break,
            _ => {}
        }
        buf.clear();
    }

    let result = PyDict::new(py);
    result.set_item("case_ids", case_ids)?;
    result.set_item("activities", activities)?;
    result.set_item("timestamps", timestamps)?;
    Ok(result)
}

// ── Sorted transitions (shared precomputation) ─────────────────────

/// Compute the "next event" arrays for every event in the log.
/// This is the shared computation behind all sort+copy+shift patterns.
///
/// Returns a dict with numpy arrays (same length as input, in ORIGINAL
/// row order — not sorted order):
///   sorted_idx:     int32  — the sort permutation (for callers that need sorted iteration)
///   next_act_code:  int32  — activity code of next event in same case (-1 for last)
///   next_ts_ns:     int64  — timestamp of next event in same case (0 for last)
///   duration_ns:    int64  — nanoseconds to next event in same case (0 for last)
///   is_last:        bool   — True for last event in each case
#[pyfunction]
fn compute_transitions<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    use numpy::{PyArray1, PyArrayMethods};

    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();

    let order = build_order(cases, ts);

    // Allocate output arrays in original row order
    let next_act = PyArray1::<i32>::zeros(py, [n], false);
    let next_ts = PyArray1::<i64>::zeros(py, [n], false);
    let duration = PyArray1::<i64>::zeros(py, [n], false);
    let is_last = PyArray1::<bool>::zeros(py, [n], false);
    let sorted_idx = PyArray1::<i32>::zeros(py, [n], false);

    // SAFETY: we exclusively own these arrays, they were just created
    unsafe {
        let na = next_act.as_slice_mut().unwrap();
        let nt = next_ts.as_slice_mut().unwrap();
        let dur = duration.as_slice_mut().unwrap();
        let il = is_last.as_slice_mut().unwrap();
        let si = sorted_idx.as_slice_mut().unwrap();

        // Fill sorted_idx
        for (i, &idx) in order.iter().enumerate() {
            si[i] = idx as i32;
        }

        // Walk sorted order, fill next-event data
        if n > 0 {
            for i in 0..order.len() - 1 {
                let cur = order[i] as usize;
                let nxt = order[i + 1] as usize;

                if cases[cur] == cases[nxt] {
                    // Same case: next event exists
                    na[cur] = acts[nxt];
                    nt[cur] = ts[nxt];
                    dur[cur] = ts[nxt] - ts[cur];
                } else {
                    // Last event in this case
                    na[cur] = -1;
                    nt[cur] = 0;
                    dur[cur] = 0;
                    il[cur] = true;
                }
            }
            // Last event in the entire log
            let last = order[n - 1] as usize;
            na[last] = -1;
            nt[last] = 0;
            dur[last] = 0;
            il[last] = true;
        }
    }

    let result = PyDict::new(py);
    result.set_item("sorted_idx", sorted_idx)?;
    result.set_item("next_act_code", next_act)?;
    result.set_item("next_ts_ns", next_ts)?;
    result.set_item("duration_ns", duration)?;
    result.set_item("is_last", is_last)?;
    Ok(result)
}

// ── Rework detection ────────────────────────────────────────────────

/// Detect rework (repeated activities) and self-loops per case.
/// Returns dict with activities (rework stats), self_loops, overall_rework_rate, etc.
#[pyfunction]
fn compute_rework<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    let order = build_order(cases, ts);

    // Per-activity: cases_with_rework (bitset), total_occ, repetition_sum, repetition_count
    let n_cases = if n > 0 { cases.iter().copied().max().unwrap_or(0) as usize + 1 } else { 0 };
    let mut act_total_occ = vec![0u64; n_acts];
    let mut act_rework_cases = vec![0u64; n_acts]; // count of cases with rework
    let mut act_rep_sum = vec![0u64; n_acts];      // sum of repetition counts for avg
    let mut act_rep_count = vec![0u64; n_acts];    // number of rework cases for avg
    let mut self_loops = vec![0u64; n_acts];
    let mut cases_with_any_rework = 0u64;

    // Per-case activity counts (reused buffer)
    let mut case_act_count = vec![0u32; n_acts];

    if n > 0 {
        let mut prev_case = cases[order[0] as usize];
        let mut prev_act = acts[order[0] as usize] as usize;
        case_act_count[prev_act] = 1;
        act_total_occ[prev_act] += 1;

        let flush_case = |case_act_count: &mut [u32], act_rework_cases: &mut [u64],
                          act_rep_sum: &mut [u64], act_rep_count: &mut [u64],
                          cases_with_any: &mut u64, n_acts: usize| {
            let mut has_rework = false;
            for a in 0..n_acts {
                let cnt = case_act_count[a];
                if cnt > 1 {
                    act_rework_cases[a] += 1;
                    act_rep_sum[a] += cnt as u64;
                    act_rep_count[a] += 1;
                    has_rework = true;
                }
                case_act_count[a] = 0;
            }
            if has_rework { *cases_with_any += 1; }
        };

        for &idx in &order[1..] {
            let idx = idx as usize;
            let cur_case = cases[idx];
            let cur_act = acts[idx] as usize;

            if cur_case != prev_case {
                flush_case(&mut case_act_count, &mut act_rework_cases,
                          &mut act_rep_sum, &mut act_rep_count,
                          &mut cases_with_any_rework, n_acts);
                prev_case = cur_case;
            }

            // Self-loop: consecutive identical activities
            if cur_act == prev_act && cur_case == prev_case {
                self_loops[cur_act] += 1;
            }

            case_act_count[cur_act] += 1;
            act_total_occ[cur_act] += 1;
            prev_act = cur_act;
        }
        // Flush last case
        flush_case(&mut case_act_count, &mut act_rework_cases,
                  &mut act_rep_sum, &mut act_rep_count,
                  &mut cases_with_any_rework, n_acts);
    }

    let total_cases = n_cases as u64;

    // Build output
    let activities = PyList::empty(py);
    let mut act_indices: Vec<usize> = (0..n_acts).filter(|&a| act_total_occ[a] > 0).collect();
    act_indices.sort_by(|&a, &b| act_labels[a].cmp(&act_labels[b]));

    for &a in &act_indices {
        let d = PyDict::new(py);
        let rework_cases = act_rework_cases[a];
        let avg_reps = if act_rep_count[a] > 0 {
            act_rep_sum[a] as f64 / act_rep_count[a] as f64
        } else { 1.0 };
        d.set_item("activity", &act_labels[a])?;
        d.set_item("total_occurrences", act_total_occ[a])?;
        d.set_item("cases_with_rework", rework_cases)?;
        d.set_item("total_cases", total_cases)?;
        d.set_item("rework_rate", (100.0 * rework_cases as f64 / total_cases.max(1) as f64 * 100.0).round() / 100.0)?;
        d.set_item("avg_repetitions", (avg_reps * 1000.0).round() / 1000.0)?;
        activities.append(d)?;
    }

    let self_loops_list = PyList::empty(py);
    let mut sl: Vec<(usize, u64)> = (0..n_acts).filter(|&a| self_loops[a] > 0)
        .map(|a| (a, self_loops[a])).collect();
    sl.sort_by(|a, b| b.1.cmp(&a.1));
    for (a, cnt) in sl {
        let d = PyDict::new(py);
        d.set_item("activity", &act_labels[a])?;
        d.set_item("count", cnt)?;
        self_loops_list.append(d)?;
    }

    let overall = (100.0 * cases_with_any_rework as f64 / total_cases.max(1) as f64 * 100.0).round() / 100.0;

    let result = PyDict::new(py);
    result.set_item("activities", activities)?;
    result.set_item("overall_rework_rate", overall)?;
    result.set_item("cases_with_rework", cases_with_any_rework)?;
    result.set_item("total_cases", total_cases)?;
    result.set_item("self_loops", self_loops_list)?;
    Ok(result)
}

// ── Edge stats ──────────────────────────────────────────────────────

/// Compute stats for a single (source → target) edge transition.
/// Returns frequency, durations, histogram, and eventually-follows fallback.
#[pyfunction]
fn compute_edge_stats<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
    source: &str,
    target: &str,
    bins: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    // Sanitize source/target the same way as Python
    let sanitize = |s: &str| -> String {
        s.replace(' ', "_").replace('/', "_").replace('\\', "_").to_lowercase()
    };
    let src_key = sanitize(source);
    let tgt_key = sanitize(target);

    // Build sanitized label → code mapping
    let san_labels: Vec<String> = act_labels.iter().map(|l| sanitize(l)).collect();
    let src_codes: Vec<usize> = (0..n_acts).filter(|&i| san_labels[i] == src_key).collect();
    let tgt_codes: Vec<usize> = (0..n_acts).filter(|&i| san_labels[i] == tgt_key).collect();

    let order = build_order(cases, ts);
    let total_cases = if n > 0 { cases.iter().copied().max().unwrap_or(0) as usize + 1 } else { 0 };

    // Direct transitions
    let mut durations: Vec<f64> = Vec::new();
    let mut cases_with = vec![false; total_cases];

    if n > 0 {
        let first = order[0] as usize;
        let mut prev_case = cases[first];
        let mut prev_act = acts[first] as usize;
        let mut prev_ts_val = ts[first];

        for &idx in &order[1..] {
            let idx = idx as usize;
            let cur_case = cases[idx];
            let cur_act = acts[idx] as usize;
            let cur_ts = ts[idx];

            if cur_case == prev_case {
                if src_codes.contains(&prev_act) && tgt_codes.contains(&cur_act) {
                    let delta = (cur_ts - prev_ts_val) as f64 / 1_000_000_000.0;
                    if delta >= 0.0 { durations.push(delta); }
                    cases_with[cur_case as usize] = true;
                }
            }
            prev_case = cur_case;
            prev_act = cur_act;
            prev_ts_val = cur_ts;
        }
    }

    // Eventually-follows fallback
    let mut is_ef = false;
    if durations.is_empty() && n > 0 {
        let mut ef_durs: Vec<f64> = Vec::new();
        let mut ef_cases = vec![false; total_cases];
        let mut trace_start = 0usize;
        let mut cur_case = cases[order[0] as usize];

        for i in 0..=order.len() {
            let new_case = if i < order.len() { cases[order[i] as usize] != cur_case } else { true };
            if new_case {
                // Process trace [trace_start..i)
                for si in trace_start..i {
                    let s_idx = order[si] as usize;
                    if !src_codes.contains(&(acts[s_idx] as usize)) { continue; }
                    for ti in (si+1)..i {
                        let t_idx = order[ti] as usize;
                        if tgt_codes.contains(&(acts[t_idx] as usize)) {
                            let delta = (ts[t_idx] - ts[s_idx]) as f64 / 1_000_000_000.0;
                            if delta >= 0.0 { ef_durs.push(delta); }
                            ef_cases[cur_case as usize] = true;
                            break;
                        }
                    }
                }
                if i < order.len() { trace_start = i; cur_case = cases[order[i] as usize]; }
            }
        }
        if !ef_durs.is_empty() {
            durations = ef_durs;
            cases_with = ef_cases;
            is_ef = true;
        }
    }

    let frequency = durations.len();
    let case_count_with = cases_with.iter().filter(|&&x| x).count();
    let case_count_without = total_cases.saturating_sub(case_count_with);
    let coverage = if total_cases > 0 { case_count_with as f64 / total_cases as f64 * 100.0 } else { 0.0 };

    let (avg, med, p95, min_d, max_d) = if !durations.is_empty() {
        durations.sort_unstable_by(|a, b| a.partial_cmp(b).unwrap());
        let sum: f64 = durations.iter().sum();
        let avg = sum / durations.len() as f64;
        let med = if durations.len() % 2 == 1 { durations[durations.len()/2] }
                  else { (durations[durations.len()/2-1] + durations[durations.len()/2]) / 2.0 };
        // Linear-interpolated quantiles, as pandas' Series.quantile in the
        // fallback (the nearest-rank index used before gave other values).
        let p95 = percentile_sorted(&durations, 95.0);
        (avg, med, p95, durations[0], *durations.last().unwrap())
    } else { (0.0, 0.0, 0.0, 0.0, 0.0) };

    // Histogram: fixed-width bins between the minimum and the 99th
    // percentile, with the same fallbacks as the pandas path.
    let histogram = PyList::empty(py);
    if !durations.is_empty() {
        let mut upper = percentile_sorted(&durations, 99.0);
        if upper == 0.0 { upper = max_d; }
        if upper <= min_d { upper = min_d + 1.0; }
        let lower = min_d;
        let width = (upper - lower) / bins as f64;
        let mut counts = vec![0u64; bins];
        for &d in &durations {
            if d > upper { counts[bins-1] += 1; continue; }
            let idx = if width > 0.0 { ((d - lower) / width) as usize } else { 0 };
            counts[idx.min(bins-1)] += 1;
        }
        for (i, &c) in counts.iter().enumerate() {
            let d = PyDict::new(py);
            d.set_item("bin_start", lower + i as f64 * width)?;
            d.set_item("bin_end", lower + (i + 1) as f64 * width)?;
            d.set_item("count", c)?;
            histogram.append(d)?;
        }
    }

    let result = PyDict::new(py);
    result.set_item("source", source)?;
    result.set_item("target", target)?;
    result.set_item("frequency", frequency)?;
    result.set_item("case_count_with", case_count_with)?;
    result.set_item("case_count_without", case_count_without)?;
    result.set_item("coverage_pct", coverage)?;
    result.set_item("avg_duration", avg)?;
    result.set_item("median_duration", med)?;
    result.set_item("p95_duration", p95)?;
    result.set_item("min_duration", min_d)?;
    result.set_item("max_duration", max_d)?;
    result.set_item("histogram", histogram)?;
    result.set_item("is_eventually_follows", is_ef)?;
    Ok(result)
}

// ── Handover-of-work network (raw counts) ───────────────────────────

/// Resource handover-of-work network with RAW counts.
///
/// Mirrors `org_mining.get_social_network`: node frequency = number of
/// events performed by a resource; edge frequency = number of times two
/// *different*, non-null resources act consecutively within the same case.
///
/// `res_codes` use -1 for null/NaN resources (pandas category code for NaN),
/// which are skipped for both node counts and handovers.
///
/// Returns a dict with: nodes (sorted by resource label), edges (sorted by
/// descending frequency), total_resources, total_handovers.
#[pyfunction]
fn compute_handover_network<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    res_codes: PyReadonlyArray1<'py, i32>,
    res_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let resources = res_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_res = res_labels.len();

    let mut res_event_count = vec![0u64; n_res];
    let mut handover: FxHashMap<(u32, u32), u64> = FxHashMap::default();

    if n > 0 {
        let order = build_order(cases, ts);
        let first = order[0] as usize;
        let mut prev_case = cases[first];
        let mut prev_res = resources[first];
        if prev_res >= 0 { res_event_count[prev_res as usize] += 1; }

        for &idx in &order[1..] {
            let idx = idx as usize;
            let cur_case = cases[idx];
            let cur_res = resources[idx];
            if cur_res >= 0 { res_event_count[cur_res as usize] += 1; }
            if cur_case == prev_case && prev_res >= 0 && cur_res >= 0 && prev_res != cur_res {
                *handover.entry((prev_res as u32, cur_res as u32)).or_insert(0) += 1;
            }
            prev_case = cur_case;
            prev_res = cur_res;
        }
    }

    // Nodes — sorted by resource label (matches Python's sorted(items())).
    let mut node_order: Vec<usize> = (0..n_res).filter(|&i| res_event_count[i] > 0).collect();
    node_order.sort_by(|&a, &b| res_labels[a].cmp(&res_labels[b]));
    let nodes = PyList::empty(py);
    for i in node_order {
        let d = PyDict::new(py);
        d.set_item("id", &res_labels[i])?;
        d.set_item("label", &res_labels[i])?;
        d.set_item("frequency", res_event_count[i])?;
        nodes.append(d)?;
    }

    // Edges — sorted by descending frequency, ties broken by labels for
    // determinism.
    let mut edge_vec: Vec<((u32, u32), u64)> = handover.into_iter().collect();
    edge_vec.sort_by(|a, b| {
        b.1.cmp(&a.1)
            .then_with(|| res_labels[a.0 .0 as usize].cmp(&res_labels[b.0 .0 as usize]))
            .then_with(|| res_labels[a.0 .1 as usize].cmp(&res_labels[b.0 .1 as usize]))
    });
    let total_handovers: u64 = edge_vec.iter().map(|(_, c)| c).sum();
    let edges = PyList::empty(py);
    for ((src, tgt), cnt) in &edge_vec {
        let d = PyDict::new(py);
        d.set_item("source", &res_labels[*src as usize])?;
        d.set_item("target", &res_labels[*tgt as usize])?;
        d.set_item("frequency", *cnt)?;
        edges.append(d)?;
    }

    let n_nodes = nodes.len();
    let result = PyDict::new(py);
    result.set_item("nodes", nodes)?;
    result.set_item("edges", edges)?;
    result.set_item("total_resources", n_nodes)?;
    result.set_item("total_handovers", total_handovers)?;
    Ok(result)
}

// ── Log statistics (single-pass) ────────────────────────────────────

/// Whole-log statistics in a single pass over the (case, ts)-sorted log.
///
/// Replaces several full-frame pandas sorts/groupbys in
/// `StatisticsService.compute_statistics`. Returns the heavy per-case
/// reductions; the Python wrapper does the cheap final shaping
/// (rounding, relative frequencies, cases-over-time bucketing).
///
/// Returns a dict with:
///   start_activities, end_activities, activity_frequencies — {label: count}
///   case_count, event_count                                — int
///   duration_avg/median/min/max                            — float seconds
///   avg_events_per_case                                    — float
///   case_start_ts                                          — list[int64 ns]
#[pyfunction]
fn compute_log_statistics<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let n_acts = act_labels.len();

    let mut start_counts = vec![0u64; n_acts];
    let mut end_counts = vec![0u64; n_acts];
    let mut act_freq = vec![0u64; n_acts];
    let mut durations: Vec<f64> = Vec::new();
    let mut case_start_ts: Vec<i64> = Vec::new();

    if n > 0 {
        let order = build_order(cases, ts);
        let first = order[0] as usize;
        let mut prev_case = cases[first];
        let mut first_act = acts[first] as usize;
        let mut last_act = acts[first] as usize;
        let mut min_ts = ts[first];
        let mut max_ts = ts[first];
        act_freq[first_act] += 1;

        for &idx in &order[1..] {
            let idx = idx as usize;
            let cur_case = cases[idx];
            let cur_act = acts[idx] as usize;
            let cur_ts = ts[idx];
            if cur_case != prev_case {
                start_counts[first_act] += 1;
                end_counts[last_act] += 1;
                // i128 promotion avoids i64 overflow on pathological timestamps
                // (e.g. NaT sentinels) — the wrapper also guards these, this is
                // defense-in-depth so a bad row can never wrap to a negative dur.
                durations.push((max_ts as i128 - min_ts as i128) as f64 / 1_000_000_000.0);
                case_start_ts.push(min_ts);
                prev_case = cur_case;
                first_act = cur_act;
                min_ts = cur_ts;
            }
            last_act = cur_act;
            max_ts = cur_ts;
            act_freq[cur_act] += 1;
        }
        // flush final case
        start_counts[first_act] += 1;
        end_counts[last_act] += 1;
        durations.push((max_ts - min_ts) as f64 / 1_000_000_000.0);
        case_start_ts.push(min_ts);
    }

    let case_count = durations.len() as u64;
    let (d_avg, d_med, d_min, d_max) = if durations.is_empty() {
        (0.0, 0.0, 0.0, 0.0)
    } else {
        let sum: f64 = durations.iter().sum();
        let avg = sum / durations.len() as f64;
        let min = durations.iter().cloned().fold(f64::INFINITY, f64::min);
        let max = durations.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
        let med = median_sorted(&mut durations);
        (avg, med, min, max)
    };
    let avg_events = if case_count > 0 { n as f64 / case_count as f64 } else { 0.0 };

    let mk_counts = |counts: &[u64]| -> PyResult<Bound<'py, PyDict>> {
        let d = PyDict::new(py);
        for (i, &c) in counts.iter().enumerate() {
            if c > 0 { d.set_item(&act_labels[i], c)?; }
        }
        Ok(d)
    };

    let result = PyDict::new(py);
    result.set_item("start_activities", mk_counts(&start_counts)?)?;
    result.set_item("end_activities", mk_counts(&end_counts)?)?;
    result.set_item("activity_frequencies", mk_counts(&act_freq)?)?;
    result.set_item("case_count", case_count)?;
    result.set_item("event_count", n)?;
    result.set_item("duration_avg", d_avg)?;
    result.set_item("duration_median", d_med)?;
    result.set_item("duration_min", d_min)?;
    result.set_item("duration_max", d_max)?;
    result.set_item("avg_events_per_case", avg_events)?;
    result.set_item("case_start_ts", case_start_ts)?;
    Ok(result)
}

// ── Prefix features (predictive process monitoring) ─────────────────

/// Build one feature row per (case, prefix-length) for the predictive
/// models — a single native pass replacing the Python triple loop that
/// materialised ~1.3M dicts and recomputed `set(prefix)` at O(L²) per case.
///
/// Returns numpy columns (row-aligned) plus the sorted set of activity codes
/// that appear in qualifying cases (>= 2 events). Timestamps are epoch ns;
/// hour/day-of-week are derived in UTC, matching pandas on UTC/naive columns.
#[pyfunction]
fn compute_prefix_features<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    use numpy::PyArray1;
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();

    let mut case_code: Vec<i32> = Vec::new();
    let mut prefix_length: Vec<i32> = Vec::new();
    let mut elapsed: Vec<f64> = Vec::new();
    let mut remaining: Vec<f64> = Vec::new();
    let mut total: Vec<f64> = Vec::new();
    let mut unique_so_far: Vec<i32> = Vec::new();
    let mut rework: Vec<i32> = Vec::new();
    let mut hour_of_day: Vec<i32> = Vec::new();
    let mut day_of_week: Vec<i32> = Vec::new();
    let mut last_act: Vec<i32> = Vec::new();
    let mut is_last: Vec<bool> = Vec::new();
    let mut present: std::collections::BTreeSet<i32> = std::collections::BTreeSet::new();

    if n > 0 {
        let order = build_order(cases, ts);

        // emit all prefix rows for one case given its sorted event slice
        let mut emit = |c_acts: &[i32], c_ts: &[i64], case: i32,
                        present: &mut std::collections::BTreeSet<i32>| {
            let ne = c_acts.len();
            if ne < 2 {
                return;
            }
            let t0 = c_ts[0];
            let total_dur = (c_ts[ne - 1] as i128 - t0 as i128) as f64 / 1_000_000_000.0;
            for &a in c_acts {
                present.insert(a);
            }
            let mut seen: FxHashMap<i32, ()> = FxHashMap::default();
            for pl in 1..ne {
                seen.insert(c_acts[pl - 1], ());
                let el = (c_ts[pl - 1] as i128 - t0 as i128) as f64 / 1_000_000_000.0;
                let uniq = seen.len() as i32;
                let secs = (c_ts[pl - 1]).div_euclid(1_000_000_000);
                let sod = secs.rem_euclid(86_400);
                let day = secs.div_euclid(86_400);
                case_code.push(case);
                prefix_length.push(pl as i32);
                elapsed.push(el);
                remaining.push(total_dur - el);
                total.push(total_dur);
                unique_so_far.push(uniq);
                rework.push(pl as i32 - uniq);
                hour_of_day.push((sod / 3_600) as i32);
                day_of_week.push(((day + 3).rem_euclid(7)) as i32);
                last_act.push(c_acts[pl - 1]);
                is_last.push(pl == ne - 1);
            }
        };

        let mut cur_acts: Vec<i32> = Vec::new();
        let mut cur_ts: Vec<i64> = Vec::new();
        let mut prev_case = cases[order[0] as usize];
        for &idx in &order {
            let idx = idx as usize;
            if cases[idx] != prev_case {
                emit(&cur_acts, &cur_ts, prev_case, &mut present);
                cur_acts.clear();
                cur_ts.clear();
                prev_case = cases[idx];
            }
            cur_acts.push(acts[idx]);
            cur_ts.push(ts[idx]);
        }
        emit(&cur_acts, &cur_ts, prev_case, &mut present);
    }

    let result = PyDict::new(py);
    result.set_item("case_code", PyArray1::from_vec(py, case_code))?;
    result.set_item("prefix_length", PyArray1::from_vec(py, prefix_length))?;
    result.set_item("elapsed_seconds", PyArray1::from_vec(py, elapsed))?;
    result.set_item("remaining_seconds", PyArray1::from_vec(py, remaining))?;
    result.set_item("total_seconds", PyArray1::from_vec(py, total))?;
    result.set_item("unique_activities_so_far", PyArray1::from_vec(py, unique_so_far))?;
    result.set_item("rework_count", PyArray1::from_vec(py, rework))?;
    result.set_item("hour_of_day", PyArray1::from_vec(py, hour_of_day))?;
    result.set_item("day_of_week", PyArray1::from_vec(py, day_of_week))?;
    result.set_item("last_act_code", PyArray1::from_vec(py, last_act))?;
    result.set_item("is_last_prefix", PyArray1::from_vec(py, is_last))?;
    result.set_item("present_acts", present.into_iter().collect::<Vec<i32>>())?;
    Ok(result)
}

// ── Batch detection (Martin et al. 2015) ────────────────────────────

/// Detect batching of (activity, resource) executions — a Rust port of
/// pm4py's `discover_batches` for single-timestamp logs (start == complete).
///
/// Per (activity, resource): sort events by time, cluster them by consecutive
/// gap <= `merge_distance` seconds (the overlapping-interval merge is a no-op
/// for point timestamps; the near-interval merge reduces to gap clustering),
/// keep clusters with >= `min_batch_size` events. A cluster is "Simultaneous"
/// when all its timestamps are equal, otherwise "Concurrent batching" (the
/// only two types reachable when start == complete). Null resources (code < 0)
/// are skipped, and so are exact repeats of a (case, timestamp) within one
/// activity-resource pair, which pm4py holds in a set.
///
/// pm4py itself over-merges: it walks its interval list in heap order rather
/// than time order, so two events hours apart can land in one batch (A-013).
/// This port merges only events whose gap is at most `merge_distance`, which
/// is the definition pm4py documents.
///
/// Returns a list of batch dicts sorted by case count (desc), then activity,
/// resource and start.
#[pyfunction]
fn compute_batches<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    res_codes: PyReadonlyArray1<'py, i32>,
    res_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
    merge_distance_secs: f64,
    min_batch_size: usize,
) -> PyResult<Bound<'py, PyList>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let resources = res_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let n = cases.len();
    let merge_ns: i64 = (merge_distance_secs * 1_000_000_000.0) as i64;

    // group (act, res) -> Vec<(ts_ns, case)>
    let mut groups: FxHashMap<(u32, u32), Vec<(i64, i32)>> = FxHashMap::default();
    for i in 0..n {
        if resources[i] < 0 {
            continue; // skip null resources
        }
        groups
            .entry((acts[i] as u32, resources[i] as u32))
            .or_default()
            .push((ts[i], cases[i]));
    }

    // each detected batch, collected then sorted by event count desc
    struct Batch {
        act: u32,
        res: u32,
        simultaneous: bool,
        n_events: usize,
        cases: Vec<i32>,
        start: i64,
        end: i64,
    }
    let mut out: Vec<Batch> = Vec::new();

    for ((act, res), mut evs) in groups {
        if evs.len() < min_batch_size {
            continue;
        }
        evs.sort_unstable(); // by (ts, case)
        evs.dedup();
        if evs.len() < min_batch_size {
            continue;
        }
        let mut i = 0usize;
        while i < evs.len() {
            // extend the cluster while consecutive gap <= merge_ns
            let mut j = i + 1;
            while j < evs.len() && evs[j].0 - evs[j - 1].0 <= merge_ns {
                j += 1;
            }
            let cluster = &evs[i..j];
            if cluster.len() >= min_batch_size {
                let start = cluster[0].0;
                let end = cluster[cluster.len() - 1].0;
                let simultaneous = start == end;
                let mut cs: Vec<i32> = cluster.iter().map(|&(_, c)| c).collect();
                cs.sort_unstable();
                cs.dedup();
                out.push(Batch {
                    act,
                    res,
                    simultaneous,
                    n_events: cluster.len(),
                    cases: cs,
                    start,
                    end,
                });
            }
            i = j;
        }
    }

    out.sort_by(|a, b| {
        b.cases
            .len()
            .cmp(&a.cases.len())
            .then_with(|| act_labels[a.act as usize].cmp(&act_labels[b.act as usize]))
            .then_with(|| res_labels[a.res as usize].cmp(&res_labels[b.res as usize]))
            .then_with(|| a.start.cmp(&b.start))
    });

    let result = PyList::empty(py);
    for b in &out {
        let d = PyDict::new(py);
        d.set_item("activity", &act_labels[b.act as usize])?;
        d.set_item("resource", &res_labels[b.res as usize])?;
        d.set_item(
            "batch_type",
            if b.simultaneous { "Simultaneous" } else { "Concurrent batching" },
        )?;
        d.set_item("num_cases", b.cases.len())?;
        d.set_item("num_events", b.n_events)?;
        d.set_item("case_codes", b.cases.clone())?;
        d.set_item("start_ns", b.start)?;
        d.set_item("end_ns", b.end)?;
        result.append(d)?;
    }
    Ok(result)
}

// ── module ──────────────────────────────────────────────────────────

#[pymodule]
fn flowminer_accel(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(discover_dfg, m)?)?;
    m.add_function(wrap_pyfunction!(discover_performance_dfg, m)?)?;
    m.add_function(wrap_pyfunction!(analyze_variants, m)?)?;
    m.add_function(wrap_pyfunction!(compute_edge_durations, m)?)?;
    m.add_function(wrap_pyfunction!(compute_efg, m)?)?;
    m.add_function(wrap_pyfunction!(token_replay_fitness, m)?)?;
    m.add_function(wrap_pyfunction!(compute_activity_durations, m)?)?;
    m.add_function(wrap_pyfunction!(compute_precision_etc, m)?)?;
    m.add_function(wrap_pyfunction!(heuristics_statistics, m)?)?;
    m.add_function(wrap_pyfunction!(compute_temporal_profile, m)?)?;
    m.add_function(wrap_pyfunction!(compute_bottlenecks, m)?)?;
    m.add_function(wrap_pyfunction!(compute_sna, m)?)?;
    m.add_function(wrap_pyfunction!(compute_case_overlap, m)?)?;
    m.add_function(wrap_pyfunction!(compute_generalization, m)?)?;
    m.add_function(wrap_pyfunction!(compute_case_durations, m)?)?;
    m.add_function(wrap_pyfunction!(parse_xes, m)?)?;
    m.add_function(wrap_pyfunction!(compute_transitions, m)?)?;
    m.add_function(wrap_pyfunction!(compute_rework, m)?)?;
    m.add_function(wrap_pyfunction!(compute_edge_stats, m)?)?;
    m.add_function(wrap_pyfunction!(compute_handover_network, m)?)?;
    m.add_function(wrap_pyfunction!(compute_log_statistics, m)?)?;
    m.add_function(wrap_pyfunction!(compute_prefix_features, m)?)?;
    m.add_function(wrap_pyfunction!(compute_batches, m)?)?;
    m.add_function(wrap_pyfunction!(inductive::discover_inductive_tree, m)?)?;
    Ok(())
}
