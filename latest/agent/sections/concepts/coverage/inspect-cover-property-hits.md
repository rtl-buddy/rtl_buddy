## Inspect cover-property hits

To read hits on labeled cover properties in a script, run the tests with `--machine`. For Verilator and xezim, the output lists each labeled user cover point as `{name, file, line, module, hits}` on the test result and in the run-level aggregate. The data comes from the per-test `coverage.dat` or xezim `coverage.json`, so you can get it without merging. RTL Buddy combines hits across tests by file, line, name and module. The same included property compiled into different modules keeps separate counts.

Other simulator families omit the field. Omitted means not collected, not zero coverage.
