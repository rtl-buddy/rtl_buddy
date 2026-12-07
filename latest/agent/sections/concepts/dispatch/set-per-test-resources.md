## Set per-test resources

Start from the project defaults. Override the testbench in `tests.yaml` when most of its tests need similar resources, or override a single test when it needs more. In this fragment of an existing suite, the tests keep the same CPU request and use different amounts of memory and time.

```yaml
testbenches:
  - name: axi_tb
    resources: {cpus: 2, mem: 8G, time: "00:30:00"}
tests:
  - name: axi_smoke
    testbench: axi_tb
  - name: axi_soak
    testbench: axi_tb
    resources: {mem: 24G, time: "04:00:00"}
```

Use `modes: {cov: {mem: 32G}}` inside a reservation if the extra memory is only needed for a coverage build. See [Per-mode reservations](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#per-mode-reservations) for how builder modes and overrides combine.
