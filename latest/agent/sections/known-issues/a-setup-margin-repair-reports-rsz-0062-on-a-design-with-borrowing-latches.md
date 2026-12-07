## A setup margin repair reports RSZ-0062 on a design with borrowing latches

A borrowing latch has setup slack of 0, so a positive `setup-margin` counts it as violating even when it has time left to borrow. OpenROAD can then warn `RSZ-0062`. Check `wns_setup_ps` for an actual negative slack and `latch_borrow_margin_ps` for the tightest latch. Set `setup-margin: 0` or omit the margin to avoid the warning. [Latch timing reports](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#read-setup-slack-on-a-design-with-latches)
