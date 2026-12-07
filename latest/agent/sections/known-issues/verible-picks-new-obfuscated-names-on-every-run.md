## Verible picks new obfuscated names on every run

Verible uses a fresh name map each run unless given one. Keep every `maps/<version>.map` so `rb release --reproduce` can rebuild an earlier release with its original names. [Reproducing a release](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/release/#reproducing-a-release)
