## Browse the model in the hub

After a synthesis or power run, start the hub from the project root and open `/phy` at the printed URL.

```bash
rb hub start --serve-viewer
```

Pick a run and sort the modules or instances by the number you want to inspect. If the pane is empty, check that `rb phys runs` lists a run with a readable manifest.

- **Run dropdown.** Entries read `run · top · backends · mode (activity) · experiment`. The newest run is the default; choose the newest entry to return to following it. Hover shows the artefact directory and fingerprint.
- **Tables.** The pane ranks modules by cells or area and instances by leakage, dynamic or total power, and filters the instance table to a module when you click it. If the clicked name is an RTL module, nothing matches and the pane says so; if it is in both namespaces, the pane prints the collision note.
- **Large tables.** The instance table shows 500 rows at a time (`show more`, `show all`). Sorting, filtering and totals cover the whole set.
- **Totals.** `dynamic` is internal plus switching power, summed in the browser. The header shows the flow's own scraped total beside the sum of the rows and says when they disagree.

`GET /phy.json` returns the `rb phys summary` payload with every row plus the `rb phys runs` listing. Use `GET /phy.json?dir=<phys dir>` to select a run from a client. [Area and power pane](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/hub/#synthpower-pane)
