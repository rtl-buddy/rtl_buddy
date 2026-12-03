## Install the nvim integration

Install the Neovim plugin for jumping to declarations and seeing waveform values in the editor. `--update` refreshes an existing installation.

```bash
rb nvim-install
rb nvim-install --update
```

Online installation needs Git and network access. The installer selects a compatible `rtl-buddy-nvim` revision and writes a setup file Neovim loads automatically. For an offline checkout, pass its path and branch.

```bash
rb nvim-install --source /path/to/rtl-buddy-nvim --ref <branch>
```

`--force` replaces a broken install. In nvim, `:checkhealth rtlbuddy` verifies the hub, language-server and wave integration.
