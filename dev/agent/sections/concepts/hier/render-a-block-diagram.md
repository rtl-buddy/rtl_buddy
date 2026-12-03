## Render a block diagram

To see how instances at the same level are wired together, generate a block diagram. From the model directory, pipe the DOT output to Graphviz to write `demo_top_block.svg`.

```bash
rb hier demo_top --format dot --block-diagram | dot -Tsvg -o demo_top_block.svg
```

This needs `rtl-buddy-sch >= 0.8.0`; older renderers fail with an upgrade message. It applies only to DOT output.
