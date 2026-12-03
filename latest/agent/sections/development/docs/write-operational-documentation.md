## Write Operational Documentation

Lead with what the reader can do and why they would do it. Give enough context for someone new to RTL Buddy to take the first step.

- Give one tested path first. Put the starting directory, required tools and inputs, and any earlier results beside the commands that need them. Link to alternatives after the first path.
- Explain unfamiliar terms where readers first need them. For example, “A regression runs tests from several suites and puts their results in one table.” Keep commands, YAML keys, filenames, and result labels exact. [Features Tour](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#run-a-regression)
- Show how to tell the step worked. Name the output file, status, or change the reader should see. Give the first check or recovery action for failures the reader is likely to see. For the template’s first test, look for `PASS` beside `basic`. If the test cannot start, open `verif/demo_tiny_alu/rtl_buddy.log`. [Quick Start](https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/#run-your-first-test)
- Keep constraints, defaults, and failure behavior where they affect the reader’s next step. Describe current behavior in the present tense. Put required upgrade history in `migrations.md`.
- Write for whoever takes the next step. In instructions an agent will follow, address the agent directly. For example, “Read `rtl_buddy.log` and report the first error.”

Keep the page short enough to scan and complete enough to use the feature safely.
