## Add an external acceptance check

An `external.<name>` entry runs a command on the layout. It passes when the command exits 0 and fails on any other exit status. The command is an argument list, or one string that `/bin/sh -c` runs:

```yaml
    external:
      precheck:
        command: [precheck, --input, "{gds}", --top, "{top}", --jobs, "{cpus}"]
        cwd: /opt/precheck
        env: {PRECHECK_MODE: strict}
```

`command`, `cwd` and `env` values may use `{gds}`, `{netlist}`, `{top}`, `{check_dir}` (the check's own artefact directory) and `{cpus}`; write `{{` and `}}` for literal braces. In a string command, each value goes in shell-quoted, so a path with spaces or shell characters stays one argument; write the placeholder without quotes of your own. A list command gets the values as they are. A relative `cwd` is relative to `signoff.yaml` after its placeholders are filled; without `cwd` the command runs in `{check_dir}`. Its output goes to `<check_dir>/<name>.log`. A command that cannot start, including a shell exit of 126 or 127, is an `ERROR`. The command inherits rb's environment, including the `PATH` of the Python environment rb runs from; a Python tool that starts `python3` itself needs its own environment first on `PATH`, for example `command: "PATH=/opt/precheck/.venv/bin:$PATH python precheck.py --input {gds}"`. An external check's name cannot be `lvs`, `magic-drc` or `dispatch`, or start with `klayout-` or `result.json`: those name built-in checks and the run's own files.
