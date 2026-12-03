## Run synthesis

Synthesis turns your design into a network of gates. With a synthesis tool and a `synth.yaml` configured for your project, list the available runs and choose one. Replace the path with your project's configuration and `smoke_synth` with a run name from the list.

```bash
uv run rb synth --list --synth-config path/to/synth.yaml
uv run rb synth smoke_synth --synth-config path/to/synth.yaml
```

See [Synthesis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/) for tool setup and how to read the reported results.
