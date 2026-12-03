## Coverage pane

After a run that collects coverage, open `/cov`. Choose a metric, sort files by lowest coverage, or select a file and check which tests hit its source points. Clicking a source location opens the connected editor, and clicking a module focuses the graph. If the landing page still shows the previous run or a disabled card, reload after the run finishes.

Use `figures` to switch the totals, file list, and tests table between per-elaboration counts (the default) and source points, like `rb cov summary --by-source`. The files and order stay the same. Hover over the header to see the other count. Open `/cov?by=source` to start on source points. The address keeps `?by=` as you switch.

From a script, send `rb hub send cov-focus TARGET --by source` or `--by elaboration` to make the same selection, including for a pane that opens later. `--by` applies even if the target is absent from the run. Omit `--by` to keep the current choice.

`GET /cov.json` uses the same totals as `rb cov summary`. `GET /cov/source?path=...` serves only files under the project root that the coverage model names. [Coverage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/)
