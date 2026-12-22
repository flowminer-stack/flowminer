# Rust core optimization: report

Branch `feat/rust-core-opt`. This file is regenerated after every round by
`python backend/scripts/bench_opt.py --render` from `report.src.md` (the prose) and
`runs.jsonl` (every measurement, one JSON object per run).

## How the numbers are measured

Each number is one task on one log in a fresh Python process, one process at a time
(`backend/scripts/bench_opt.py`). Wall and CPU time cover the task only, not loading the
log or importing modules. CPU is user plus system time of the process, so CPU above wall
means several cores were busy. Peak RSS is the whole process, loaded log included; "RSS at
start" is what the process held right before the task, for scale.

"before" is commit `bfc8a6a`: `feat/rust-core` after the misc track merged, plus the fix
for the missing-activity panic. "now" is the tip of this branch at the last round. The
tasks are the ones of `bench_switch.py` (the calls the app makes), on sepsis (15k events),
BPIC 2019 (1.6M), BPIC 2018 (2.5M, long traces), BPIC 2019 x4 (6.4M) and x6 (9.6M), plus
XES and OCEL file reads and an XES write.

A run is killed after 180 s and shown as "gave up". `conformance.alignment` gives the
aligner a 600 s budget, so on the big logs it runs into that limit by design, before and
now; `conformance.alignment_inline` is the same call with the 5 s budget a request gets,
so its wall time is the budget, and what changes is how many variants get aligned in it.

## End-to-end task times, before and now

{{table before now}}

## The optimizations

### 1. One encoding of the log per request, done in Rust (`36fe547`)

Every native function works on integer codes for case and activity. A discovery request
turned the two string columns into codes four or five times with pandas
(`astype("category")` or `factorize`), and that was 60 to 80% of its time: on BPIC 2019
the miners themselves took 30 to 100 ms of a 0.8 to 1.6 s request.

`log_factorize_str` (Rust) reads the Python str objects of a column in place, without
copying them, and returns the same codes pandas would: in order of first appearance, or
ranked in sorted order. A row whose string equals the previous row's costs one comparison,
so a column sorted by case hardly touches the hash table. `app/services/pm/encoding.py`
keeps the codes of one frame for the length of one service call (`with shared(df)`), so
discovery, durations, start and end activities and the DFG share them. Nothing is cached
after the call. A column that is not plain str (missing values, numbers, categoricals)
keeps the pandas path, which gives the same codes.

The same commit replaces the comparison sort every native function started with (events by
case, time, row) by one pass that checks whether the rows are already in order and a
counting sort by case when they are not.

{{table before now only=discovery.,process_tree.}}

### 2. Token-replay precision, replay on all cores, no per-case dicts (`108b090`)

Precision asks, for every marking a log prefix reaches, which activities the model allows
next, silent transitions included. That search ran breadth first to its 20,000-marking
limit for almost every marking of an Inductive Miner net with many silent choices. It was
3.0 s of the 4.7 s token replay of BPIC 2019, and on small logs with a flower-like model it
was far worse: a generated log of 400 cases took 12.6 s, a 20,000-event one 33 s.

The search now stops as soon as every label has been found (the answer cannot change after
that), keeps its markings in one arena with a hash it updates per firing, and the distinct
markings are searched on all cores. Order and limit are unchanged, so the numbers are the
same to the last bit. The 400-case log takes 8 ms, the 20,000-event one 15 ms, precision on
BPIC 2019 against its IM model 4.9 s to 0.3 s.

Token replay and generalization replay the variants on all cores. The replay now returns
the generalization as well, so the service replays the log once instead of twice. The
service used to build one result dict per case (hundreds of MB on a million cases) and now
reads one result per distinct variant, for token replay and for footprints.

{{table before now only=conformance.token_replay,conformance.footprints}}

### 3. Alignment LP (`e40d7bd`)

The marking-equation LP was 80% of alignment time. The simplex keeps a basis mask instead
of searching the basis for every column, sums reduced costs row by row, updates only the
columns where the pivot row is not zero, and stops maintaining the artificial columns
after phase I. The constraint matrix depends on the net alone and is built once. Every sum
runs in the same order as before, so pivots, LP solutions, visited states and the
alignments returned are identical. Sepsis against its Inductive Miner model, all variants
to the end: 17.1 s to 5.4 s wall, 136 s to 42 s CPU.

{{table before now only=conformance.alignment}}

### 4. XES writing streams to disk (`4003bbf`)

`write_xes` built a reordered copy of the frame, a Python list and then a Rust String for
every text cell, the whole document as one String, and that again as bytes. The writer now
takes the row order as an array, reads text cells from the frame's own str objects and
writes the file a megabyte at a time. The bytes written are the same.

The same commit stops `discover_sna` from copying the frame to turn the resource column
into str, and `working_together` from walking every resource of the log for every case.

{{table before now only=xes.write,org.}}

### 5. XES reading (`3d16f90`)

`read_xes` decompressed the file in Python and gave Rust the whole XML text (2 GB for BPIC
2018). Rust kept every cell as a 40-byte tagged value with its own heap string. Now the
file is parsed while it is read and gunzipped, a column stores its cells in their own type
(text as indices into a per-column dictionary), and a plain attribute goes from the tag's
bytes to its column with no intermediate objects. Text columns come back as object arrays,
which pandas takes without the copy a list needs. 4,000 generated documents (nested
attributes, escapes, duplicate keys, mixed kinds, events outside traces) parse the same
before and after.

{{table before now only=xes.read}}

### 6. ILP miner on all cores, OCEL attribute tables (`c413f06`)

The ILP miner solves one integer program per causal pair, each independent of the others.
They now run on all cores and are kept in pair order, so the net is the same.

Reading an OCEL turned the long (owner, attribute, value) rows into one column per
attribute with `drop_duplicates` and `pivot`, half of the Python side of a read. That is
now a grouping by attribute code and one assignment per column.

{{table before now only=advanced.ilp}}

### 7. Cluster and feature summaries (`6095fc8`)

`cluster_log` summarised each cluster with a `groupby.apply` and a `sort_values` per case,
and `get_features` tested every cell of the feature table on its own. Both work on whole
columns now. What is left of clustering is mostly scikit-learn's KMeans.

{{table before now only=advanced.cluster,advanced.features,advanced.correlation}}

### 8. Concurrency check of Alpha and Heuristics maps in Rust (`29e76da`)

The process map of an Alpha or Heuristics net marks activities that can run in parallel. It
finds them by walking up to 2,000 reachable markings, which was Python with Counters and
frozensets and took 0.1 to 0.3 s of a request that now takes 0.2 s otherwise. The same
search in Rust gives the same relation. Measured in the next full pass; the table of
section 1 shows `discovery.alpha` and `discovery.heuristic` before this change.

### 9. OCEL strings interned while parsing (`87b2c0e`)

The OCEL parsers made a String for every attribute name, type, qualifier, object id and
text value of every row, then hashed and freed each one when the Python strs were built.
Every string column now holds indices into one table of distinct strings that is filled
as the file is read. A repeated string costs a hash lookup and no allocation, and becomes
one Python str shared by all its rows (the object ids of the relations share the strs of
the objects table). 403 generated JSON documents with odd values (numbers as ids, null
qualifiers, nested values, wrong types that must be refused) give the same result or the
same refusal as before.

{{table before now only=ocel.read}}

### 10. OCEL clean-up by row number (`0220cc1`)

After parsing, the reader dropped relations to unknown objects, repeated (event, object)
pairs, and events and objects without relations, all by comparing id strings: four `isin`,
a `drop_duplicates` and two index lookups over every relation. On the Age of Empires log
(2.4M events, 10.4M relations) that was 6 of the 8 s of Python. The parser knows events and
objects by row, so it now returns the object row of each relation and the last row of each
id, and the clean-up is a few integer passes. 200 generated files with repeated ids,
dangling relations and attribute changes read the same before and after. The table of
section 9 includes this change.

### 11. XES parsed on all cores, frames built without copying columns (`2bd59f7`)

A trace is self-contained: nothing the parser knows carries from one `<trace>` to the next
except the row count. The reader cuts the document at trace starts into pieces of 4 MB,
parses the pieces on all cores while the file is still being read and gunzipped, and joins
their columns in document order as they finish. A cut is never made where a comment or a
CDATA section may be open. With a cut forced between every two traces, 4,000 generated
documents (now also with comments and CDATA between traces) give the same columns as one
pass.

Three more changes took most of the memory out:

- `read_xes` gives the arrays Rust made to the frame as they are. pandas otherwise copies
  them into one block per dtype, which held every text column of BPIC 2018 twice (1 GB).
- `format_dataframe` copied the frame, filtered it and sorted it, three full copies. It
  now works out the final row order first and copies each column once.
- `write_xes` made a new str for every cell of an object column holding bools or numbers
  (a boolean attribute that some events lack is such a column). Rust writes `str(cell)`
  itself.

BPIC 2018 read: same frame, hashed column by column. Written file: same SHA-1.

{{table before now only=xes.}}

### 12. OCEL 2.0 JSON read a stretch at a time (`fac61a2`)

The reader loaded the whole file and turned it into structs before filling its columns, so
the file and a second form of it were in memory at once. It now walks the top-level object
itself, hands each event and each object to serde on its own, and keeps 16 MB of the file
loaded. Anything but the usual shape (OCEL 1.0 keys, a repeated key, a wrong type, text
after the document) is parsed the old way, so results and errors for those are unchanged.
The window was tested down to one byte, where every value straddles a reload.

The relations frame is now built from its arrays without pandas copying them into one
block per dtype. That copy was a 1.3 GB spike on the Age of Empires log.

{{table before now only=ocel.read}}

### 13. Long columns coded on all cores, medians by selection (`056f369`)

On the 9.6M-event log the two string columns still took 0.8 s to code: half for the codes
and half for ranking 1.5M distinct case ids, which went through the hash table a second
time. A long column is now coded in stretches of 65,536 rows on all cores, and the
stretches are renumbered in row order, which gives the numbering of one pass. The
distinct values are ranked by a parallel sort with no table. 0.8 s became 0.4 s.

Edge and activity durations took the median of each group with a full sort, one group
after the other. They now select the median and handle all groups at once. The mean is
still summed in arrival order, so it is the same to the last bit.

### 14. XES writer inner loop (`d446b82`)

Per cell the writer built an array view for the value and another for the mask, escaped
text one character at a time, formatted dates through `format!` and assembled each line
from five pieces. It now holds each column as slices, keeps everything of a line that
comes before the value ready per column, copies text that needs no escaping in one go and
prints dates digit by digit. pandas no longer computes a missing-value mask for a text
column that has a value in every cell. BPIC 2018: 7.2 s to 2.4 s, same SHA-1.

### 15. ILP miner constraint table (`554d332`)

After every solve the miner checks all prefix constraints: 750,000 rows of 43 counts on
BPIC 2018, by every core at once, so the pass is bound by memory traffic. The counts now
sit in one flat table of bytes (u32 when a count exceeds 255) instead of a Vec per row,
and the batch of most violated rows is selected instead of sorting every violated row.
Two thirds of the remaining CPU time is the integer solver (microlp), which this work
does not touch.

{{table before now only=advanced.ilp,xes.write}}

### 16. OCEL parser picks the relations and reads the event times (`089cfb0`)

Two passes pandas made over every relation and event move into the parser, which has what
they need at hand. Relations are stored event by event, so the last one of each (event,
object) pair is found inside one event's run, without hashing ten million pairs. Event
times in plain ISO 8601 (`2021-03-04T05:06:07`, optional fraction, optional `Z` or
`+01:00`) become ns as the strings are interned, each distinct one once. Anything else is
left to pandas, and so is a column that mixes times with and without an offset: pandas
gives the ones without an offset the offset of their neighbours there, which a per-string
parser cannot reproduce. Checked against pandas on 4,000 single strings and 300 columns.

{{table before now only=ocel.read}}

### 17. First N cases from the case codes (`f6eb33d`)

Clustering, features, ILP and correlation mining run on the first 20,000 cases of a bigger
log. Finding them took `nunique`, `unique` and `isin` over the case column. With the
column coded in order of first appearance they are the codes below 20,000.

{{table before now only=advanced.}}

### 18. Fewer allocations in variant counting and alignment search (`ada6c5e`)

The Inductive Miner made a Vec for every case before looking its trace up among the
variants. It reuses one buffer and copies only a variant it has not seen. The aligner kept
one Vec of LP values per search state. They sit in one arena now. Same variants in the same
order, same alignments and state counts. Small: a few percent on discovery of logs with
millions of cases.

### 19. XES: pieces joined on their own thread, trace attributes once per trace (`d64419b`, `1b8da9e`)

After section 11 the thread that reads and gunzips the file also joined the parsed pieces,
one column after another: 1.7 s of the 3.6 s BPIC 2018 took to parse, most of it
renumbering the strings of id columns. A separate thread joins now, each column of a piece
on its own core, while the reader keeps reading.

BPIC 2018 has 62 trace attributes over 2.5M events, and the reader filled in every cell of
those columns one by one. It now hands `read_xes` one value per trace and the number of
rows it covers, and numpy repeats them.

A different gzip backend (zlib-rs instead of miniz_oxide) made no difference and was not
kept.

{{table before now only=xes.read}}

### 20. Inductive Miner builds a node's DFG once (`f2be487`)

A node of the Inductive Miner that finds no cut tries its fall-throughs, and three of them
built the directly-follows graph of the same sublog again, a pass over every event each:
four builds where one is enough. They take the node's graph now. The concurrent-activity
fall-through looks activities up in a table instead of by binary search per event. On
BPIC 2018 the miner went from 0.21 s to 0.13 s. Mining the sublogs of a cut side by side
and trying the fall-through candidates on all cores is in the same commit; on these logs
the time is at the root, so that part changes little.

### 21. Prefix tree for precision replayed on all cores (`1349e4a`)

Precision replays every distinct prefix of the log once to find the marking it reaches:
1.2M prefixes on BPIC 2018, on one core, which after section 2 was most of what precision
took. The top of the prefix tree is walked until it has fanned out into a few hundred
subtrees, and those are replayed side by side, each with its own table of markings.
BPIC 2018 against its IM model: 0.53 s to 0.26 s, same number.

{{table before now only=conformance.token_replay,discovery.inductive,process_tree.}}

### 22. ILP miner keeps its prefix rows in one table (`34d11be`)

The miner held every distinct prefix twice as a Vec of counts, once in its row list and
once in the set that finds repeats: 300 MB for the 750,000 prefixes of BPIC 2018. Rows go
straight into the flat count table now, and a repeat is found by its hash and a look at
the table. Peak RSS on BPIC 2018 went from 977 MB to 828 MB. Same rows in the same order,
same net.

### 23. OCEL JSON writer reads strings in place (`809f6f7`)

The writer copied every id, type, attribute name, qualifier and text value into a String on
the way in, and the Python side built a list with one attribute name per value. Strings are
now written from the Python strs where they are, a string that needs no escaping skips the
escaper, and attribute names travel as codes into a short list. The files are
byte-identical on the eleven test logs and on 120 generated ones with odd values (inf,
quotes, numpy scalars, timestamps).

A second commit takes the pandas work out of the way: relation ids are matched to event
and object rows by one pass of the Rust string coder over both columns instead of a hash
index over millions of Python strings, and columns that hold a str in every cell skip
their `astype(str)`, `fillna` and missing-value masks.

{{table before now only=ocel.write}}

### 24. OCEL events and objects parsed on all cores (`71ac337`)

After section 12 the JSON parse itself, serde on one core at 400 MB/s, was most of an OCEL
read. A first attempt to spread it over the cores lost to its own scan for element ends
(see below). This one needs no scan. The reader cuts the `events` and `objects` arrays
where an element with a leading `"id"` seems to start (relationships and attributes are
arrays of objects too, so `},{` alone is not enough), parses the pieces side by side and
adds them in file order. A cut may still fall inside a nested value, so every piece is
checked from both ends: its elements must fill it exactly, comma to comma. If one does not,
the file is read on one core as before. If a piece runs into the end of the array, the
reader goes back to that point and carries on from there. A file whose elements do not
start with their id is read without cuts.

Peak memory goes up a little (115 MB on the Boston log): parsed pieces wait their turn to
be added.

{{table before now only=ocel.read}}

## Tried and dropped

- Fat LTO with one codegen unit in the release profile: no measurable change on alignment,
  XES reading, precision, ILP or OCEL parsing (all within run-to-run noise), and the build
  went from 10 s to 38 s. Not kept.
- Coding the OCEL string columns on all cores before taking the GIL: slower than doing it
  on one core (1.0 s against about 0.6 s on the Boston log). The strings were allocated by
  the parser thread, and twelve threads freeing them fight over that thread's allocator
  arena. Not kept. The real fix is to never allocate a String per row, which means
  interning while deserializing; that is on the list below.

- Sorting the encoded columns once per request, so that each native function reads its
  events front to back instead of through its own permutation: 0 to 10% on a log in time
  order, nothing on a log in case order, and 100 MB more memory at 9.6M events. Not kept.
- A column-wise layout of the ILP constraint table (read only the columns where the
  candidate place has an arc): no better than rows, because early candidates have arcs
  nearly everywhere. The byte-wide row table is what helped.

- Parsing the events and objects of an OCEL JSON file in batches on all cores (a scan for
  the end of each element on one core, serde on the others, symbols merged in file order):
  CPU time went from 7 s to 11 s on the Age of Empires log and wall time did not move. The
  scan, the copy into batches and the merge cost what the cores saved. Not kept. A small
  table of recently seen strings in front of the symbol table changed nothing either:
  the time is in serde's parsing, about 400 MB/s, not in the lookups.

- A flat table of input arcs for the silent-closure search of precision (one array instead of a Vec per transition): no measurable change. Not kept.

## Correctness checks

- `tests/pm_parity` (compares with pm4py 2.7.22.4): 963 passed, 4 skipped, unchanged.
- Full backend suite at the tip (after round 5): 3505 passed, 14 skipped (3298 before this work, plus the tests added here).
- Differential goldens, old build against new: about 60 steps per log (service results,
  `app.services.pm` functions, `rust_accel` wrappers, XES round trip) on 21 logs, from
  generated logs of a few hundred events to BPIC 2019 x6. 1,311 steps compared, all equal, checked again after each round.
  The logs include shuffled rows, rows ordered by time, missing values, integer and
  categorical case ids and non-ASCII names. The one step that needs care is the ILP
  service result, which lists places from a Python set, so its order changes from run to
  run on the old build too; compared as sets it is equal.
- OCEL: 209 steps on 11 files (JSON 1.0 and 2.0, XML, SQLite, up to the Boston log with
  617k relations), all equal.
- XES: frames hashed column by column on BPIC 2017, equal; written files byte-identical.
- Alignments: same costs, same alignments, same visited and queued state counts.

## Bug fixed on the way

Every `rust_accel` wrapper, SNA, case overlap and the ILP miner panicked on a frame with a
missing case id or activity (the category code -1 was used as an index). Those rows are now
left out (`bfc8a6a`, `tests/test_pm_missing_values.py`). The feature tables wrote such an
event into the last case's row; they skip it now.

## Next

What is left, biggest first, as of the last round. Most of it is in code this work does not
change, or needs a decision.

- Age of Empires OCEL (1.5 GB JSON): 3.4 s. Adding the parsed pieces to the columns, on one core, is now the limit, then building the Python columns.
- Alignment: a full alignment of sepsis takes 5 s on 8 threads. The aligner uses at most 8
  by design. On a 16-core machine that is half the cores: raising the cap would halve the
  wall time and double the worst-case memory (512 MB per search). Left for a decision. In
  the search itself, 60% of the CPU time is the LP; making it faster without changing which
  optimal solution it returns (and so which alignment the user sees) is not obvious.
- XES reading of BPIC 2018: 3.6 s. Gunzip on one core is 1.1 s of it and building the
  Python columns another 1 s.
- ILP miner on BPIC 2018: 3 s on 16 cores, two thirds of it in the integer solver (microlp).
- Clustering: 1.6 to 2.5 s, of which scikit-learn's KMeans is 1.1 to 2 s.
- XES writing of BPIC 2018: 2.7 s on one core. It reads Python strs, so it holds the GIL.
- OCEL JSON writing of the Age of Empires log: 3.4 s, about half in Rust (one core) and half in pandas.
- Precision on Inductive Miner models where the silent-closure search hits its
  20,000-marking limit (BPIC 2019): 0.25 s, all of it that search.
- Flat tasks on the 9.6M-event log take 0.8 to 1.3 s and peak 300 to 600 MB above the loaded
  frame. The frame itself (1.9 GB of Python strings for 9.6M events) is what dominates
  memory, and that is a decision about how the app stores logs, outside the mining core.
- `ConformanceService.find_deviations` filters the whole frame once per deviating case. No
  route calls it today; if one ever does, it needs a grouped pass first.
