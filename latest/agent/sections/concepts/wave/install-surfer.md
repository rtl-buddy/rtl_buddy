## Install Surfer

Use mainline Surfer to open FST and VCD waveform files directly. For the live editor features in this guide, build the `rtl-buddy` branch of the Surfer fork.

```bash
git clone https://github.com/rtl-buddy/surfer.git ../surfer
cd ../surfer
git checkout rtl-buddy
cargo build --release
```

Put the binary on `PATH` or set its path in `cfg-surfer` in `root_config.yaml`. Check that RTL Buddy can find it with `uv run rb tool-check --explain surfer`. [RTL Buddy Surfer fork](https://github.com/rtl-buddy/surfer/tree/rtl-buddy)
