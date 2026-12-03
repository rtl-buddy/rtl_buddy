## See what your checks catch

Mutation testing makes small changes to the design and checks whether your verification catches them. The template installs the mutation engine when you sync the environment. Reuse the formal tools from the previous example to see whether the counter’s properties catch each change.

```bash
(cd fpv/demo_abv/demo_abv_basic && uv run rb mut run)
```

The run caught 7 of 12 changes. Look at the surviving changes in `mut_report.json` to see what your checks missed. For example, `m0007_assign_drop` changed a signal the properties can observe and still went undetected. [Mutation testing](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/mut/)
