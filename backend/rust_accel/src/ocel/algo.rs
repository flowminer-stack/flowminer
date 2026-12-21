//! Object-centric algorithms over an OCEL held as integer codes.
//!
//! Python passes the events (activity code, timestamp in ns) and the
//! event-object relations (event position, object position). Everything
//! here is built from two views of the relations:
//!
//! * the lifecycle of each object: its events ordered by timestamp, and
//!   by relation order for equal timestamps;
//! * the objects of each event, in relation order.
//!
//! The OC-DFG follows van der Aalst and Berti, "Discovering object-centric
//! Petri nets" (2020): per object type, an edge a -> b for every pair of
//! consecutive events in an object's lifecycle. The object graphs and the
//! per-object features are defined in the docstrings of
//! `app/services/pm/ocel.py`.

use numpy::{IntoPyArray, PyArrayMethods, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PySet};
use rustc_hash::{FxHashMap, FxHashSet};

pub struct Ocel {
    pub n_obj: usize,
    pub ev_time: Vec<i64>,
    /// CSR: events of each object, by time, then relation order.
    pub life_off: Vec<usize>,
    pub life_ev: Vec<u32>,
    /// CSR: objects of each event, in relation order.
    pub eo_off: Vec<usize>,
    pub eo_obj: Vec<u32>,
}

impl Ocel {
    pub fn build(ev_time: &[i64], rel_ev: &[i64], rel_obj: &[i64], n_obj: usize) -> PyResult<Ocel> {
        let n_ev = ev_time.len();
        if rel_ev.len() != rel_obj.len() {
            return Err(PyValueError::new_err("relation arrays differ in length"));
        }
        for (&e, &o) in rel_ev.iter().zip(rel_obj) {
            if e < 0 || e as usize >= n_ev || o < 0 || o as usize >= n_obj {
                return Err(PyValueError::new_err("relation points outside the events or objects"));
            }
        }
        let mut life_off = vec![0usize; n_obj + 1];
        for &o in rel_obj {
            life_off[o as usize + 1] += 1;
        }
        for i in 0..n_obj {
            life_off[i + 1] += life_off[i];
        }
        let mut fill = life_off.clone();
        let mut life_ev = vec![0u32; rel_obj.len()];
        for (&e, &o) in rel_ev.iter().zip(rel_obj) {
            life_ev[fill[o as usize]] = e as u32;
            fill[o as usize] += 1;
        }
        for o in 0..n_obj {
            // Stable: simultaneous events keep the relations' order.
            life_ev[life_off[o]..life_off[o + 1]].sort_by_key(|&e| ev_time[e as usize]);
        }
        let mut eo_off = vec![0usize; n_ev + 1];
        for &e in rel_ev {
            eo_off[e as usize + 1] += 1;
        }
        for i in 0..n_ev {
            eo_off[i + 1] += eo_off[i];
        }
        let mut fill = eo_off.clone();
        let mut eo_obj = vec![0u32; rel_ev.len()];
        for (&e, &o) in rel_ev.iter().zip(rel_obj) {
            eo_obj[fill[e as usize]] = o as u32;
            fill[e as usize] += 1;
        }
        Ok(Ocel { n_obj, ev_time: ev_time.to_vec(), life_off, life_ev, eo_off, eo_obj })
    }

    pub fn life(&self, o: usize) -> &[u32] {
        &self.life_ev[self.life_off[o]..self.life_off[o + 1]]
    }

    pub fn objs(&self, e: usize) -> &[u32] {
        &self.eo_obj[self.eo_off[e]..self.eo_off[e + 1]]
    }

    fn first(&self, o: usize) -> Option<u32> {
        self.life(o).first().copied()
    }

    fn last(&self, o: usize) -> Option<u32> {
        self.life(o).last().copied()
    }

    /// Edges of one object graph. Symmetric kinds give each unordered pair
    /// once, oriented so that `rank[a] < rank[b]`.
    pub fn graph(&self, kind: &str, rank: &[i64]) -> PyResult<Vec<(u32, u32)>> {
        let symmetric = match kind {
            "object_interaction" | "object_cobirth" | "object_codeath" => true,
            "object_descendants" | "object_inheritance" => false,
            _ => return Err(PyValueError::new_err(format!("unknown graph type {kind}"))),
        };
        let mut seen: FxHashSet<(u32, u32)> = FxHashSet::default();
        let mut out = Vec::new();
        let n_ev = self.ev_time.len();
        for e in 0..n_ev {
            let objs = self.objs(e);
            let e = e as u32;
            for (i, &a) in objs.iter().enumerate() {
                for (j, &b) in objs.iter().enumerate() {
                    if i == j || a == b {
                        continue;
                    }
                    let (au, bu) = (a as usize, b as usize);
                    let keep = match kind {
                        "object_interaction" => true,
                        "object_cobirth" => self.first(au) == Some(e) && self.first(bu) == Some(e),
                        "object_codeath" => self.last(au) == Some(e) && self.last(bu) == Some(e),
                        // b starts its lifecycle in an event where a already lived.
                        "object_descendants" => self.first(bu) == Some(e) && self.first(au) != Some(e),
                        // a ends its lifecycle in the event that starts b. Two
                        // objects that both begin and end in this one event
                        // don't inherit from each other.
                        _ => {
                            self.last(au) == Some(e)
                                && self.first(bu) == Some(e)
                                && !(self.first(au) == Some(e) && self.last(bu) == Some(e))
                        }
                    };
                    if !keep {
                        continue;
                    }
                    let pair = if symmetric && rank[au] > rank[bu] { (b, a) } else { (a, b) };
                    if seen.insert(pair) {
                        out.push(pair);
                    }
                }
            }
        }
        Ok(out)
    }
}

fn arr<'py, T: numpy::Element + Copy>(a: &PyReadonlyArray1<'py, T>) -> PyResult<Vec<T>> {
    Ok(a.as_slice()?.to_vec())
}

/// OC-DFG edge counts per (object type, a, b): traversals (one per object
/// per consecutive pair), distinct objects, distinct event pairs.
#[pyfunction]
pub fn ocel_ocdfg<'py>(
    py: Python<'py>,
    ev_act: PyReadonlyArray1<'py, i32>,
    ev_time: PyReadonlyArray1<'py, i64>,
    rel_ev: PyReadonlyArray1<'py, i64>,
    rel_obj: PyReadonlyArray1<'py, i64>,
    obj_type: PyReadonlyArray1<'py, i32>,
) -> PyResult<Bound<'py, PyDict>> {
    let act = arr(&ev_act)?;
    let ot = arr(&obj_type)?;
    let oc = Ocel::build(ev_time.as_slice()?, rel_ev.as_slice()?, rel_obj.as_slice()?, ot.len())?;
    type Key = (i32, i32, i32);
    let mut total: FxHashMap<Key, i64> = FxHashMap::default();
    let mut uniq: FxHashMap<Key, FxHashSet<u32>> = FxHashMap::default();
    let mut couples: FxHashMap<Key, FxHashSet<(u32, u32)>> = FxHashMap::default();
    for o in 0..oc.n_obj {
        let life = oc.life(o);
        for w in life.windows(2) {
            let k = (ot[o], act[w[0] as usize], act[w[1] as usize]);
            *total.entry(k).or_insert(0) += 1;
            uniq.entry(k).or_default().insert(o as u32);
            couples.entry(k).or_default().insert((w[0], w[1]));
        }
    }
    let mut keys: Vec<Key> = total.keys().copied().collect();
    keys.sort();
    let d = PyDict::new(py);
    d.set_item("type", keys.iter().map(|k| k.0).collect::<Vec<_>>().into_pyarray(py))?;
    d.set_item("a", keys.iter().map(|k| k.1).collect::<Vec<_>>().into_pyarray(py))?;
    d.set_item("b", keys.iter().map(|k| k.2).collect::<Vec<_>>().into_pyarray(py))?;
    d.set_item("total", keys.iter().map(|k| total[k]).collect::<Vec<_>>().into_pyarray(py))?;
    d.set_item("unique_objects", keys.iter().map(|k| uniq[k].len() as i64).collect::<Vec<_>>().into_pyarray(py))?;
    d.set_item("event_couples", keys.iter().map(|k| couples[k].len() as i64).collect::<Vec<_>>().into_pyarray(py))?;
    Ok(d)
}

/// Object graph edges as (source, target) object positions.
#[pyfunction]
pub fn ocel_objects_graph<'py>(
    py: Python<'py>,
    kind: &str,
    ev_time: PyReadonlyArray1<'py, i64>,
    rel_ev: PyReadonlyArray1<'py, i64>,
    rel_obj: PyReadonlyArray1<'py, i64>,
    obj_rank: PyReadonlyArray1<'py, i64>,
) -> PyResult<(Bound<'py, numpy::PyArray1<i64>>, Bound<'py, numpy::PyArray1<i64>>)> {
    let rank = arr(&obj_rank)?;
    let oc = Ocel::build(ev_time.as_slice()?, rel_ev.as_slice()?, rel_obj.as_slice()?, rank.len())?;
    let edges = oc.graph(kind, &rank)?;
    let src: Vec<i64> = edges.iter().map(|e| e.0 as i64).collect();
    let tgt: Vec<i64> = edges.iter().map(|e| e.1 as i64).collect();
    Ok((src.into_pyarray(py), tgt.into_pyarray(py)))
}

/// Per object: first and last timestamp, the activity names of its
/// lifecycle (a list) and the ids of the objects it shares an event with
/// (a set). Objects without events get empty values.
#[pyfunction]
pub fn ocel_objects_summary<'py>(
    py: Python<'py>,
    ev_act: PyReadonlyArray1<'py, i32>,
    ev_time: PyReadonlyArray1<'py, i64>,
    rel_ev: PyReadonlyArray1<'py, i64>,
    rel_obj: PyReadonlyArray1<'py, i64>,
    act_names: Bound<'py, PyList>,
    obj_ids: Bound<'py, PyList>,
) -> PyResult<Bound<'py, PyDict>> {
    let act = arr(&ev_act)?;
    let n_obj = obj_ids.len();
    let oc = Ocel::build(ev_time.as_slice()?, rel_ev.as_slice()?, rel_obj.as_slice()?, n_obj)?;
    let names: Vec<Bound<'py, PyAny>> = act_names.iter().collect();
    let ids: Vec<Bound<'py, PyAny>> = obj_ids.iter().collect();
    let mut start = vec![i64::MIN; n_obj];
    let mut end = vec![i64::MIN; n_obj];
    let lifecycles = PyList::empty(py);
    let interacting = PyList::empty(py);
    let mut mark = vec![u32::MAX; n_obj];
    for o in 0..n_obj {
        let life = oc.life(o);
        if let (Some(&f), Some(&l)) = (life.first(), life.last()) {
            start[o] = oc.ev_time[f as usize];
            end[o] = oc.ev_time[l as usize];
        }
        let acts = PyList::empty(py);
        for &e in life {
            let a = act[e as usize];
            acts.append(names.get(a as usize).ok_or_else(|| PyValueError::new_err("activity code out of range"))?)?;
        }
        lifecycles.append(acts)?;
        let set = PySet::empty(py)?;
        for &e in life {
            for &p in oc.objs(e as usize) {
                if p as usize != o && mark[p as usize] != o as u32 {
                    mark[p as usize] = o as u32;
                    set.add(&ids[p as usize])?;
                }
            }
        }
        interacting.append(set)?;
    }
    let d = PyDict::new(py);
    d.set_item("start", start.into_pyarray(py))?;
    d.set_item("end", end.into_pyarray(py))?;
    d.set_item("activities", lifecycles)?;
    d.set_item("interacting", interacting)?;
    Ok(d)
}

/// The per-object feature table for the objects at `rows` (object
/// positions). Fixed columns, then one count per activity, one count of
/// interacting objects per object type, the number of distinct activities,
/// and the directly-follows paths as a sparse (row, path, count) table.
#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn ocel_features<'py>(
    py: Python<'py>,
    ev_act: PyReadonlyArray1<'py, i32>,
    ev_time: PyReadonlyArray1<'py, i64>,
    rel_ev: PyReadonlyArray1<'py, i64>,
    rel_obj: PyReadonlyArray1<'py, i64>,
    obj_type: PyReadonlyArray1<'py, i32>,
    obj_rank: PyReadonlyArray1<'py, i64>,
    rows: PyReadonlyArray1<'py, i64>,
    n_acts: usize,
    n_types: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let act = arr(&ev_act)?;
    let ot = arr(&obj_type)?;
    let rank = arr(&obj_rank)?;
    let rows = arr(&rows)?;
    let n_obj = ot.len();
    let oc = Ocel::build(ev_time.as_slice()?, rel_ev.as_slice()?, rel_obj.as_slice()?, n_obj)?;

    // Row of each object in the output, so per-type neighbour counts are
    // kept for the requested rows only.
    let mut row_of = vec![usize::MAX; n_obj];
    for (r, &o) in rows.iter().enumerate() {
        if o < 0 || o as usize >= n_obj {
            return Err(PyValueError::new_err("feature row is not an object position"));
        }
        row_of[o as usize] = r;
    }
    let mut nbr_types = vec![0f64; rows.len() * n_types];
    let degree = |kind: &str, nbr_types: &mut Vec<f64>| -> PyResult<(Vec<f64>, Vec<f64>)> {
        let mut ins = vec![0f64; n_obj];
        let mut outs = vec![0f64; n_obj];
        let count_types = kind == "object_interaction";
        for (a, b) in oc.graph(kind, &rank)? {
            outs[a as usize] += 1.0;
            ins[b as usize] += 1.0;
            if count_types {
                // Each unordered pair comes once, so each neighbour counts once.
                for (x, y) in [(a, b), (b, a)] {
                    let r = row_of[x as usize];
                    let t = ot[y as usize];
                    if r != usize::MAX && t >= 0 && (t as usize) < n_types {
                        nbr_types[r * n_types + t as usize] += 1.0;
                    }
                }
            }
        }
        Ok((ins, outs))
    };
    let (i_in, i_out) = degree("object_interaction", &mut nbr_types)?;
    let (d_in, d_out) = degree("object_descendants", &mut nbr_types)?;
    let (h_in, h_out) = degree("object_inheritance", &mut nbr_types)?;
    let (b_in, b_out) = degree("object_cobirth", &mut nbr_types)?;
    let (c_in, c_out) = degree("object_codeath", &mut nbr_types)?;
    // Degree centrality over the interaction graph's nodes (objects with at
    // least one interaction), as networkx defines it.
    let n_nodes = (0..n_obj).filter(|&o| i_in[o] + i_out[o] > 0.0).count();
    let denom = if n_nodes > 1 { (n_nodes - 1) as f64 } else { 1.0 };

    // Directly-follows paths over every object's lifecycle (all types).
    let mut path_ids: FxHashMap<(i32, i32), usize> = FxHashMap::default();
    let mut paths: Vec<(i32, i32)> = Vec::new();
    for o in 0..n_obj {
        for w in oc.life(o).windows(2) {
            let k = (act[w[0] as usize], act[w[1] as usize]);
            if !path_ids.contains_key(&k) {
                path_ids.insert(k, paths.len());
                paths.push(k);
            }
        }
    }

    const FIXED: usize = 12;
    let width = FIXED + n_acts + n_types + 1;
    let mut m = vec![0f64; rows.len() * width];
    let (mut p_row, mut p_id, mut p_cnt) = (Vec::new(), Vec::new(), Vec::new());
    for (r, &o) in rows.iter().enumerate() {
        let o = o as usize;
        let row = &mut m[r * width..(r + 1) * width];
        let life = oc.life(o);
        if let (Some(&f), Some(&l)) = (life.first(), life.last()) {
            let (t0, t1) = (oc.ev_time[f as usize], oc.ev_time[l as usize]);
            row[0] = life.len() as f64;
            row[1] = (t1 - t0) as f64 / 1e9;
            row[2] = t0 as f64 / 1e9;
            row[3] = t1 as f64 / 1e9;
        }
        let deg = i_in[o] + i_out[o];
        row[4] = deg / denom;
        row[5] = deg;
        row[6] = d_in[o];
        row[7] = d_out[o];
        row[8] = h_in[o];
        row[9] = h_out[o];
        row[10] = b_in[o] + b_out[o];
        row[11] = c_in[o] + c_out[o];
        let mut distinct = 0;
        for &e in life {
            let a = act[e as usize] as usize;
            if a >= n_acts {
                return Err(PyValueError::new_err("activity code out of range"));
            }
            if row[FIXED + a] == 0.0 {
                distinct += 1;
            }
            row[FIXED + a] += 1.0;
        }
        row[FIXED + n_acts..FIXED + n_acts + n_types].copy_from_slice(&nbr_types[r * n_types..(r + 1) * n_types]);
        row[FIXED + n_acts + n_types] = distinct as f64;
        let mut counts: FxHashMap<usize, i64> = FxHashMap::default();
        for w in life.windows(2) {
            let k = (act[w[0] as usize], act[w[1] as usize]);
            *counts.entry(path_ids[&k]).or_insert(0) += 1;
        }
        let mut cs: Vec<(usize, i64)> = counts.into_iter().collect();
        cs.sort();
        for (pid, c) in cs {
            p_row.push(r as i64);
            p_id.push(pid as i64);
            p_cnt.push(c as f64);
        }
    }
    let d = PyDict::new(py);
    let matrix = numpy::PyArray1::from_vec(py, m).reshape([rows.len(), width])?;
    d.set_item("matrix", matrix)?;
    d.set_item("path_a", paths.iter().map(|p| p.0).collect::<Vec<_>>().into_pyarray(py))?;
    d.set_item("path_b", paths.iter().map(|p| p.1).collect::<Vec<_>>().into_pyarray(py))?;
    d.set_item("path_row", p_row.into_pyarray(py))?;
    d.set_item("path_id", p_id.into_pyarray(py))?;
    d.set_item("path_count", p_cnt.into_pyarray(py))?;
    Ok(d)
}
