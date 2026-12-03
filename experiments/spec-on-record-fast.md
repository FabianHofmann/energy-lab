# spec-on-record-fast

Status: answered

Issue: #20

## In short

- **The question.** [spec-on-record](spec-on-record.md) found the direct
  DuckDB path slower than pandas. Was the path only written badly?
- **Partly, yes.** The old direct path (E) spent 5.6 s on 69 keys that
  pandas reads in about 1 s. A tuned path (H) also reads them in about 1 s.
- **Time: a tie.** At 300 buses × 4380 snapshots, H builds in 10.8 s, lazy
  pandas (C) in 11.0 s, eager pandas (B) in 11.6 s. The gap to C is smaller
  than the run-to-run spread.
- **Memory: a small win.** H peaks 8 % below B and C on series data at
  300 buses (3081 against 3364 MB). There is no gain at 50 buses or below.
- **DuckDB cannot win by much.** 90 % of the build is not the read of
  these keys. A read that cost nothing would save 1.1 s of 11.8 s.
- **Only PyPSA changed.** linopy and datarecord are untouched. linopy needs
  no new input form.
- **Next.** The direct read is no longer a cost. The next gain is in the
  checks and providers, which still read the record through pandas.

## Question

With a careful implementation, does the direct DuckDB path of the spec
build beat lazy pandas (C) and eager pandas (B) in time and peak memory?
If not, where is the floor, and why?

## Branches

| Repository | Branch | Head | Why it changes |
| ---------- | ------ | ---- | -------------- |
| PyPSA | `exp/spec-on-record-fast` | `5c866557` | the tuned direct path, on `exp/spec-on-record` @ `ded77f19` |
| linopy | `exp/spec-on-record` | `206f3f4e` | unchanged |
| datarecord | `main` | `c7264478` | unchanged |
| mathspec | `main` | `1ea31a70` | unchanged |

The branches of `spec-on-record` are untouched. Builds A to E run here on
the same commits as the new builds, in the same sweep.

| Build | What it is |
| ----- | ---------- |
| A | network in memory; a reference only, it reads no file |
| B | whole record loaded into pandas, then the build |
| C | lazy network, every key through pandas |
| D | plain keys as DuckDB tables, one row per unit × snapshot |
| E | D, but a table leaves out the dims it does not vary along |
| F | E with lean SQL: the default comes from a join onto the label grid |
| G | DuckDB returns row positions, numpy lays them out, linopy gets an array |
| H | G, and the objective check asks the record, not pandas |

## Result

Detail, method and all tables:
[`sweep.md`](https://github.com/FabianHofmann/energy-lab/blob/exp/spec-on-record-fast/experiments/spec-on-record-fast/sweep.md).
Protocol as in `spec-on-record`: fresh process per run, minimum of 3, time
from the record file after imports, peak RSS minus RSS after imports,
`consistency_check=False`, no solve. Labels: *ran*, *read*, *inferred*.

Size sweep, series data, total s / peak MB (ran):

| Buses × snapshots | B | C | D | E | F | G | H | A (ref) |
| ----------------- | - | - | - | - | - | - | - | ------- |
| 10 × 168 | 5.5 / 85 | 5.4 / 87 | 6.7 / 118 | 6.2 / 107 | 5.8 / 103 | 5.8 / 91 | 5.5 / 92 | 3.0 / 30 |
| 50 × 730 | 5.9 / 176 | 5.6 / 175 | 7.6 / 319 | 6.4 / 222 | 5.9 / 211 | 5.4 / 176 | 5.4 / 176 | 2.9 / 114 |
| 100 × 1460 | 6.2 / 456 | 6.0 / 462 | 9.5 / 882 | 7.2 / 546 | 6.5 / 543 | 6.0 / 430 | 6.0 / 428 | 3.5 / 383 |
| 300 × 2190 | 8.5 / 1749 | 8.0 / 1754 | 18.3 / 3594 | 10.2 / 2084 | 9.2 / 1984 | 8.0 / 1609 | 7.8 / 1601 | 5.4 / 1668 |
| 300 × 4380 | 11.6 / 3363 | 11.0 / 3364 | 30.4 / 6883 | 15.2 / 3729 | 11.9 / 3807 | 10.9 / 3098 | 10.8 / 3081 | 8.3 / 3272 |

Density sweep at 100 × 1460, same cells (ran):

| Variant | B | C | D | E | F | G | H | A (ref) |
| ------- | - | - | - | - | - | - | - | ------- |
| series | 6.2 / 456 | 6.0 / 462 | 9.5 / 882 | 7.2 / 546 | 6.5 / 543 | 6.0 / 430 | 6.0 / 428 | 3.5 / 383 |
| broadcast | 6.7 / 444 | 6.2 / 443 | 10.2 / 888 | 7.2 / 413 | 6.7 / 410 | 6.0 / 417 | 6.2 / 415 | 3.3 / 378 |
| sparse | 6.7 / 546 | 6.4 / 537 | 10.5 / 990 | 7.7 / 536 | 7.1 / 522 | 6.4 / 516 | 6.5 / 519 | 3.6 / 478 |

Where the time goes at 300 × 4380, one instrumented run, s (ran):

| Step | C | E | H |
| ---- | - | - | - |
| the 69 plain keys | 1.14 | 5.57 | 0.86 |
| everything else | 10.7 | 11.7 | 9.8 |

One run per path, with about 0.5 s of noise, and C's key cost is counted
a little differently from H's. Only E's column stands out.

- **The direct path ties lazy pandas in time** [F1]. G and H are within
  0.3 s of C at every size from 50 buses. A cell's spread is 0.2 to 2.1 s,
  so the sign of the gap is not established. Ran.
- **It beats eager pandas by a little** [F2]. H is 0.1 to 0.8 s faster than
  B from 50 buses on. C already was. Ran.
- **It needs less memory on series data** [F3]. 7 to 8 % below B and C at
  300 buses; the run ranges do not overlap (ran). On static data E and F
  save as much, so the dense layout is not the cause there. Cause inferred: C holds the series twice, as
  pandas frames and as linopy's arrays; G holds only the arrays.
- **E lost to its SQL, then to the table form** [F4]. E joined a default
  row to every coordinate, so a window ran over 7.9 M rows: 3.3 s. The
  labelled long table then cost 1.0 s and 700 MB: DuckDB writes a string
  label per row and linopy matches it back to a position. Ran.
- **linopy needs no new input form** [F5]. G hands linopy an array over
  the dims the rows name, the same form the pandas path hands. Ran.
- **The floor is the rest of the build** [F6]. Of C's 11.8 s: open 1.1,
  spec render 2.2, static frames for checks and providers 1.1, provider
  keys 0.4, `check()` 0.3, linopy 5.4. Ran (budget), inferred (the bound).
- **Small models pay a fixed cost** [F7]. At 10 × 168, G is 0.4 s behind
  C: the path plans its queries whatever the size. Ran.
- **Static frames are still read twice** [F8]. Checks and providers load
  all 11 static frames into pandas (1.1 s); G reads the static keys again
  from DuckDB (0.1 s). Read.

What was tried, at 300 × 4380 (ran):

| Change | Effect | Kept |
| ------ | ------ | ---- |
| default by a join onto the label grid (F) | E 15.2 → 11.9 s | yes |
| positions in DuckDB, `fetchnumpy`, numpy layout (G) | a series key 1.16 → 0.16 s | yes |
| one query per type for static keys (G) | 66 queries 0.57 → 0.11 s | yes |
| G as a whole | E 15.2 → 10.9 s, 3729 → 3098 MB | yes |
| objective check off the record (H) | −0.1 s, inside the spread | yes |
| DuckDB threads 1 / 2 / 4 | 0.17 / 0.10 / 0.06 s; 4 is the default | no change |
| `preserve_insertion_order=false` | no gain | dropped |

Checks (ran): A to H build equal models at 10 × 48 for all three densities
(`linopy.testing.assert_model_equal`). PyPSA's three spec test files: 257
passed, 1 xfailed.

An independent review (ran, read) found the timed region the same for all
builds, B and C untouched by the diff, and every table cell equal to
`sweep.json`. It repeated the equality check at 300 × 4380: G and H equal
A, and all 69 direct keys go as arrays. Open points it raised:

- G places values by row position. It relies on the record's `_pos`
  matching the pandas index order (`row_number() OVER ()`, no `ORDER BY`).
  A mismatch would misplace values without an error. It held in every
  check.
- The unit test asserts that some key goes as an array, not all.
- `sweep.json` holds no commit hash and no timestamp.
- The probe (H) can differ from pandas for a network with no snapshots.

Not tried: providers and `check()` as queries; one scan per series
attribute over all types; multi-period snapshots and `int` or `str`
parameters in G (they fall back to the table path); stochastic networks
in the sweep; networks above 300 × 4380.

## Follow-ups

The tuned path (`record.py`) is experimental code. It is not proposed for
merge as it is: it ties C, and it reaches into private backend state.

1. `mathspec`: nothing.
2. `linopy`: nothing new. PyPSA/linopy#1225 (a table may leave out a dim)
   is not needed by G; PyPSA/linopy#1224 stays a bug fix worth landing.
3. `datarecord`: a read that places rows, `place(rel, labels, flags)` →
   positions in place of labels. It replaces `settle` plus the default-row
   workaround for a consumer that wants arrays. Only if the direct path is
   pursued.
4. `pypsa`, PyPSA/PyPSA#2230: public forms of `RecordSource._attributes`,
   `._con` and `._settled`; one relation per attribute over all types.
5. `pypsa`, PyPSA/PyPSA#2128: record-aware checks and providers. This is
   the only read-side gain left (F6, F8).

New issues: none yet.

## Against spec-on-record

| Claim there | Here | Evidence |
| ----------- | ---- | -------- |
| the direct path (D) costs 1.2 to 2.6 times B's time | confirmed for D; reproduced | ran |
| E costs 1.0 to 1.3 times B's time | confirmed for E; a tuned path costs 0.9 to 1.0 times | ran (F1, F2) |
| the direct path needs a linopy change to come close (PyPSA/linopy#1225) | refuted: G needs no linopy change | ran (F5) |
| E uses less memory than B only on static data | confirmed; G and H use less on series data too | ran (F3) |
| the input data is not the cost, so no read path can save much | confirmed | ran (F6) |
| do not merge the direct path now | stands, for a different reason: it ties, it does not lose | inferred |
