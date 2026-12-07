## CTS puts a buffer in front of every input pin on a clock net

Clock tree synthesis treats a clock-forwarding buffer's input as another sink. Its output then picks up delay from the clock tree. Use [`cts-root-taps`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#forward-a-clock-with-a-root-tap) to keep that input on the root net.
