## Install the nvim integration

Install the Neovim plugin for jumping to declarations and seeing waveform values in the editor.

```bash
rb nvim-install
```

Online installation needs Git and network access. Neovim loads the generated setup automatically. For an offline checkout, pass its path and branch.

```bash
rb nvim-install --source /path/to/rtl-buddy-nvim --ref <branch>
```

Use `--update` to refresh an installation or `--force` to replace a broken one. In Neovim, `:checkhealth rtlbuddy` verifies the hub, language-server and wave integration.
