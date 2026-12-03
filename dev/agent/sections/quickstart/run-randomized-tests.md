## Run randomized tests

From the suite directory, run the same test with a different random seed or run a batch with separate seeds. The replay command below reruns the third iteration of the batch with its saved seed.

```bash
uv run rb test basic --rnd-new
uv run rb randtest basic 5
uv run rb randtest basic 5 --rnd-rpt 3
```

Look for each iteration's log and seed in its own directory, such as `artefacts/basic/run-0003/`.
