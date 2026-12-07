## Add an external acceptance check

An `external.<name>` entry runs an acceptance checker on the layout. Use an argument list or a shell command string:

```yaml
    external:
      precheck:
        command: [precheck, --input, "{gds}", --top, "{top}", --jobs, "{cpus}"]
        cwd: /opt/precheck
        env: {PRECHECK_MODE: strict}
```

In a shell command, leave placeholders unquoted so RTL Buddy can quote their values. Write `{{` and `}}` for literal braces. If the checker needs its own Python environment, put it first on `PATH`. The [YAML reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#signoffyaml) lists the placeholders, working directory rules, and reserved check names.

Look for the command's output in `<check_dir>/<name>.log`. Exit 0 is `PASS`. A nonzero checker exit is `FAIL`. A launch failure, including exit 126 or 127 for a shell command, is `ERROR`.
