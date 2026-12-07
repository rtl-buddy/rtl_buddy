## Roll up a hierarchy

Use `rb phys instance u_cpu` to find a block’s power. The command rolls up the saved leaf values under that path and lists the leaves, highest power first. Use either dots or slashes between path components, as in `u_cpu.u_leaf` or `u_cpu/u_leaf`.

- `match` is `exact` for a path that names a row and `prefix` for a subtree.
- A path that is both a row and a prefix of other rows rolls up to the row alone. The rows below it are listed and counted in `child_count` for navigation, and the console says they are not in the total.
- The rollup adds the four power columns only. The model has no per-cell area, so area comes from `rb phys module`.
