## Artifact locking is per tree and per host

The artefact lock coordinates writers on one host. It cannot protect a shared tree across NFS hosts, and dispatched workers skip it. Give concurrent runs separate [run tags](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/#namespace-concurrent-runs). If the filesystem cannot lock or a previous run holds the tree, see [Handle an artefact lock](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/#handle-an-artefact-lock).
