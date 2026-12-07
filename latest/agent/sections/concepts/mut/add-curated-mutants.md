## Add curated mutants

`mutants` lists hand-written faults the operators cannot express, such as a flipped product bit or an off-by-one index. Each entry is a unified diff, scored like a generated mutant: in its own copy of the model tree, against the same baseline and kill oracles, with one entry in the report.

```yaml
operators: []
mutants:
  - name: alu_prod_bit2
    patch: mutants/alu_prod_bit2.patch
  - name: alu_lane_swap
    patch: mutants/alu_lane_swap.patch
    strip: 1
```

Make patches from the model directory with `git diff --relative`. A missing patch file stops the campaign at configuration load. A patch that no longer applies marks that mutant `ERRORED`. Check the mutation column or the `mut_runner.user_mutant_not_applied` warning for Git's message. Patches must stay inside the model tree.

User mutants run before generated mutants. The campaign budget and `per_file` counts cover generated mutants only. See the [patch and scope fields](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#mutyaml) for name rules, path resolution and `strip`.
