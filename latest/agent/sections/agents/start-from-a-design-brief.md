## Start from a design brief

If you’re new to RTL Buddy, ask your agent to walk you through creating a project from the template and running its first test. Give it [Quick Start](https://rtl-buddy.github.io/rtl_buddy/latest/quickstart/), or open your new repository in the agent if you’ve already created it.

Tell the agent which target to use, what the design should do, and what you want to see when it finishes. Try this brief after setting up the wafer.space demo in the project template.

> Use the wafer.space `0p5x0p5` slot and `5v` libraries. Make the counter advance by two and keep its existing pad wiring. Update the pad-level test to expect 198 on the 100th enabled clock edge. Run the RTL test, build the GDS, repeat the test on the routed netlist, and run all sign-off checks. Report the GDS path and each check's verdict.

The local sign-off report records the outcome of the configured checks. wafer.space runs its own acceptance check after submission. [Tape Out on wafer.space](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/)
