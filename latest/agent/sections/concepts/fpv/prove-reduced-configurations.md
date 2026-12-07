## Prove reduced configurations

When the full state space is impractical, use `params` to shrink a width or depth:

```yaml
verifications:
  - name: my_block_proof_k8
    desc: my_block proof at K=8
    tool: sby
    model: my_block
    top: my_block
    params:
      K: 8
    mode: bmc
    depth: 24
```

A reduced proof covers only that configuration. Keep a full-size run at a feasible depth if the shipping configuration also needs it. See [FPV parameter syntax](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#fpvyaml) for the rules for strings and whitespace.
