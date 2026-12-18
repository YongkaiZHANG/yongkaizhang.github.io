# SKY130 top-metal power delivery

The [study](index.html) uses the [Tiny Tapeout 3 wrapper](https://github.com/TinyTapeout/tinytapeout-03/tree/b2fae94bfc1c06b789efb840b2af60144351be3b). Only met4, via4 and met5 drawing geometry is read. The two selected rows have 112 two-cut access arrays each. All currents are normalized test inputs.

## Reproduction

Run in this directory with Python 3.12 and ngspice on PATH.

```sh
python -m pip install klayout==0.30.14
python tt03/extract.py --check
```

The script downloads and checks SHA-256 digests of the DEF and compressed GDS. Supply an offline directory containing both original filenames with `--cache DIR`. Omit `--check` to regenerate the published files. The drawings are derived from the upstream design under the [Apache license](tt03/LICENSE.txt).

The shared strap calculation terminates at the met4 side of each via array. The single-load loop separately includes the short met4 segments to the marked probes. The script compares nodal voltages with ngspice and rejects a missing cut in a copy. Feed nodes are ideal. The normalized rail profiles cannot establish real operating currents, full-chip IR drop or EM margins.

The layer-independent DC solver, verification and placement utilities remain available in research002 and research003. With SuiteSparse development headers installed, run `python -m pip install -r research003/requirements.txt` and `python -m unittest research003.test_gate_a` for the numerical checks.
