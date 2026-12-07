## Tool-path fallback can select another installation

If you see a warning that RTL Buddy selected a tool from `PATH`, check that the directory in `root_config.yaml` contains the requested executable. Without that executable, RTL Buddy may use a matching one on `PATH` and warns once per process. After changing `root_config.yaml`, `.rtl-buddy/.env`, or your environment, restart long-running `rb hub` and `rb mcp` processes.
