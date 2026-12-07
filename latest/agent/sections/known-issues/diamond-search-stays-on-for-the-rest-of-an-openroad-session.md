## Diamond search stays on for the rest of an OpenROAD session

After one diamond-search legalization, later legalizations in the same session also use it, even with the stage setting unset. An explicit return to negotiation fails at setup. Use `stages: true` to change engines between stages. [Choose the legalizer per stage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#choose-the-legalizer-per-stage)
