## CTS stops on a dont-touch instance whose input is on a clock net

CTS fails with `ODB-0370` if it tries to move an input pin of a [dont-touch](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#keep-instances-unchanged) instance. For a buffer that forwards the clock, name its input in [`cts-root-taps`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#forward-a-clock-with-a-root-tap).
