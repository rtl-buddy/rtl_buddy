## Check proof quality

After a run passes, check that the result covers the behavior you intended to verify. For example, a rule that says what must happen after a request can pass if the constraints prevent every request. Keep the default analyses on and check that the properties catch a deliberate mistake.

- The cone of influence (COI) tells you which design cells can affect an assertion. With `coi: true` (the default), the summary reports the fraction of those cells and counts assumptions that are disconnected from every assertion. A disconnected assumption has no effect on the checks, and a connected one may still be unnecessary. Missing Yosys or a failed analysis warns and leaves COI unavailable. The proof verdict stays the same.
- The vacuity check asks whether a rule's starting condition, its antecedent, can occur. RTL Buddy runs a cover for each single-line `|->` or `|=>` antecedent. An antecedent the cover does not reach is reported as vacuous. Missing results are unknown. This check is on by default for `bmc` and `prove`, and off for `cover` and `live`. Set `vacuity: false` to turn it off for a run.
- A run that proves properties with `abc pdr` uses a separate engine for vacuity covers. To choose a different cover solver, set [`vacuity_engines`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#fpvyaml).
- **Negative check.** Mutate the RTL, or strengthen a property beyond the design guarantee, and confirm the expected assertion fails. [Mutation testing](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/mut/) automates this across a suite.
