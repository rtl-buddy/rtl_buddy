## A `pin-constraints` file must not constrain a port that has an exact pin

A `set_io_pin_constraint -region` that excludes an exact pin can cause `PPL-0107` on another pin. Leave exact pins out of `pin-constraints`. If every signal port has an exact pin, the flow skips `place_pins` and those constraints have no effect. [Place IO pins](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#place-io-pins)
