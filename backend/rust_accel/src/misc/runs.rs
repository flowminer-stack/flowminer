//! Writing a big document as runs rendered on all cores.
//!
//! The XES and OCEL writers produce gigabytes of text from columns that
//! hold Python strs. A run (a few thousand traces, events or objects) is
//! turned into bytes by a worker thread that reads those strs in place.
//! The calling thread keeps the GIL the whole time, so no Python code runs
//! and the strs cannot change or go away under the workers. A worker
//! cannot ask Python for anything, though: a run that needs to (the text
//! of a number, an error message) reports that, and the calling thread
//! renders it again itself.
//!
//! Groups of runs go to a second thread that writes them in order while
//! the next group is rendered. Copying a gigabyte into the page cache
//! takes longer than producing it on sixteen cores.

use pyo3::prelude::*;
use std::sync::mpsc;

pub(crate) enum RunsError {
    Render(PyErr),
    Write(std::io::Error),
}

/// Render runs `0..n` and pass their bytes to `write` in order.
///
/// `render(k, buf, py)` appends run k to `buf`. Called without `py` on a
/// worker, it returns false if it needs Python, and is then called again
/// with `py` on the calling thread, where it must finish or fail.
pub(crate) fn write_runs<W, R>(py: Python<'_>, n: usize, write: W, render: R) -> Result<(), RunsError>
where
    W: FnMut(&[u8]) -> std::io::Result<()> + Send,
    R: Fn(usize, &mut Vec<u8>, Option<Python<'_>>) -> PyResult<bool> + Sync,
{
    use rayon::prelude::*;
    let n_bufs = rayon::current_num_threads().max(1);
    // Two sets of buffers go back and forth: one being rendered into, one
    // being written.
    let (to_writer, from_main) = mpsc::sync_channel::<(Vec<Vec<u8>>, usize)>(0);
    let (to_main, from_writer) = mpsc::channel::<Vec<Vec<u8>>>();
    std::thread::scope(|threads| {
        let writer = threads.spawn(move || {
            let mut write = write;
            let mut result = Ok(());
            for (bufs, used) in from_main {
                if result.is_ok() {
                    result = bufs[..used].iter().try_for_each(|b| write(b));
                }
                let _ = to_main.send(bufs);
            }
            result
        });
        let mut spare: Vec<Vec<Vec<u8>>> = vec![(0..n_bufs).map(|_| Vec::new()).collect(); 2];
        let mut rendered: PyResult<()> = Ok(());
        let mut next = 0usize;
        while next < n && rendered.is_ok() {
            let group = next..n.min(next + n_bufs);
            next = group.end;
            let mut bufs = match spare.pop() {
                Some(b) => b,
                None => match from_writer.recv() {
                    Ok(b) => b,
                    Err(_) => break,
                },
            };
            let done: Vec<PyResult<bool>> = group
                .clone()
                .into_par_iter()
                .zip(bufs.par_iter_mut())
                .map(|(k, buf)| {
                    buf.clear();
                    render(k, buf, None)
                })
                .collect();
            for ((k, ok), buf) in group.clone().zip(done).zip(bufs.iter_mut()) {
                let ok = match ok {
                    Ok(true) => Ok(()),
                    Ok(false) => {
                        buf.clear();
                        render(k, buf, Some(py)).map(|_| ())
                    }
                    Err(e) => Err(e),
                };
                if rendered.is_ok() {
                    rendered = ok;
                }
            }
            if rendered.is_err() || to_writer.send((bufs, group.len())).is_err() {
                break;
            }
        }
        drop(to_writer);
        let written = writer.join().expect("the writing thread does not panic");
        match (rendered, written) {
            (Err(e), _) => Err(RunsError::Render(e)),
            (_, Err(e)) => Err(RunsError::Write(e)),
            _ => Ok(()),
        }
    })
}
