## Install and verify

RTL Buddy needs Python 3.11 or newer. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run these commands in the directory containing your project's `pyproject.toml`. If your project does not have one yet, create it there with `uv init --bare --python 3.11`.

```bash
uv add rtl_buddy
uv run rb --version
```

The second command prints the installed version. When you add RTL Buddy, `uv` also installs the Python packages it needs.
