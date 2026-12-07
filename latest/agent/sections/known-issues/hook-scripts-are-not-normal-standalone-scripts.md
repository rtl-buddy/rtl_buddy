## Hook scripts are not normal standalone scripts

If a hook produces no output, keep the required code at module scope and use the [paths supplied to hooks](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/plugins/#handle-hook-execution-context). To capture a child process's output in the run log, print it from the hook.
