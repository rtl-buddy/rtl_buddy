## Open a formal counterexample

If a formal check finds a sequence that violates a property, open that counterexample as a waveform. Run from the directory containing `fpv.yaml`.

```bash
uv run rb wave-fpv demo_fpv_counter_safety
```

`rb wave-fpv` opens the first counterexample trace under the verification’s artefacts in the configured Surfer entry. Use `-c` for another config and `--surfer <name>` to choose a different entry. Mainline Surfer works for viewing these traces. Editor annotation is available on simulation waveforms opened with `rb wave`.

If the trace is missing, check the formal run’s result. The command reports when the verification has not run, passed without a counterexample, or produced no trace.
