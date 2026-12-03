## Roll up a hierarchy

Use `rb phys instance <path>` to find a block’s power. The command adds the saved leaf values under that path when you query it.

- `match` is `exact` for a path that names a row and `prefix` for a subtree.
- A path that is both a row and a prefix of other rows rolls up to the row alone. The rows below it are listed and counted in `child_count` for navigation, and the console says they are not in the total.
- The rollup adds the four power columns only. The model has no per-cell area, so area comes from `rb phys module`.
