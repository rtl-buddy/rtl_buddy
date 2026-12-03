## Configure a campaign

Create a `mut.yaml` for the set of changes and checks you want to run. The example mutates `alu.sv` and checks each change with a proof and two simulation tests.

```yaml
rtl-buddy-filetype: mut_config

model: demo_top
model_path: ../../design/demo_top/models.yaml
design_file: ../../design/demo_top/rtl/alu.sv

operators: [arith_flip, bit_op_flip, cond_negate, cond_const]

verify:
  fpv_config: ../../fpv/demo/fpv.yaml
  verification: demo_fpv_alu_safety
  test_config: ../../verif/demo/tests.yaml
  tests: [alu_smoke, alu_random]
  assertions: true

budget:
  max_mutants: 100
  per_file_cap: null
  time_budget_minutes: null
  schedule: sequential

scope:
  include: []
  exclude: []
```

`design_file` is the baseline target and must be inside the directory containing `models.yaml`. RTL Buddy runs the baseline through your configured checks and evaluates each mutant in its own copy of that model tree. See [YAML formats](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/) for the full schema.
