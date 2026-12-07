## Post-route hold repair drops the extracted parasitics of a net it leaves unchanged

An ECO hold repair can try a buffer, undo it, and leave that net on a slower estimate. The endpoint appears to pass until extraction reports the original hold miss again. The [two-pass hold repair](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#post-route-repair-rounds) works around that. With OpenROAD older than 26Q2 or signal RC set per technology, both passes use the session's RC. `pnr.log` identifies that case.
