## Coverage pane

After collecting coverage, open `/cov` to find missed source points or see which tests exercised a covered point. Select a source location to open the connected editor, or a module to focus the graph. Reload after a new run. [Coverage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/)

Use `figures` to switch the totals, file list, and tests table between per-elaboration counts (the default) and source points, like `rb cov summary --by-source`. The files and order stay the same. Hover over the header to see the other count. Open `/cov?by=source` to start on source points. The address keeps `?by=` as you switch.

From a script, send `rb hub send cov-focus TARGET --by source` or `--by elaboration` to make the same selection, including for a pane that opens later. `--by` applies even if the target is absent from the run. Omit `--by` to keep the current choice.
