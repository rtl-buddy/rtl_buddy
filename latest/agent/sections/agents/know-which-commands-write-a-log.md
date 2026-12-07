## Know which commands write a log

Flow commands (`test`, `regression`, `synth`, `power`, and so on) write `<command_root>/rtl_buddy.log`, replacing the previous run's log.

Read-only queries and flow `--list` preserve that log. Debug the flow using the log that produced its artefacts. [Command paths and locking](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/#handle-an-artefact-lock)
