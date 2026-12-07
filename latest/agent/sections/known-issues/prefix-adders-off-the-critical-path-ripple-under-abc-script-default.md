## Prefix adders off the critical path ripple under `abc-script: default`

ABC's default area recovery can turn `+/choices/` adders into ripple chains when they are off the module's critical path. Use `abc-script: delay` to retain log depth. A run with an explicit `+/choices/` map already selects `delay` when the script is unset. [Prefix adders](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#keep-prefix-adders-log-depth-with-the-delay-preset)
