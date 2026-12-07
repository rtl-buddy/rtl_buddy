## A hardened block's timing model stops a forwarded clock

An ordinary clock-to-output timing arc stops clock propagation through a hardened block. In a chain, downstream blocks can be left unclocked. Use [`abstract: {forwarded-clocks: arc}`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#forward-a-clock-through-a-hardened-block), or declare each forwarded clock on its output in the parent's SDC.
