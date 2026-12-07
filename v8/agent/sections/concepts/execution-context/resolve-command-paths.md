## Resolve command paths

For example, run `basic` from `repo/design/block` and point to its suite in `repo/verif/block`.

```bash
cd repo/design/block
rb test basic -c ../../verif/block/tests.yaml
```

Open `repo/verif/block/artefacts/basic/` for the test output and `repo/verif/block/rtl_buddy.log` for the suite log. Relative input and output paths on the command line start from your shell directory. For example, `rb filelist model out.f ...` writes `out.f` in `repo/design/block` when run there.

The path names in this guide identify those directories.

| Anchor | Meaning |
| --- | --- |
| `invocation_cwd` | The shell directory where you run `rb` |
| `command_root` | The directory containing the command's primary configuration, such as `tests.yaml` |
| `artifact_root` | `<command_root>/artefacts/`, or `<command_root>/artefacts/.runs/<tag>/` under `--run-tag` |

RTL Buddy uses the command root to place artefacts, build scratch files, and `rtl_buddy.log`.
