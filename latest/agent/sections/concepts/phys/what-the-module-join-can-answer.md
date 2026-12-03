## What the module join can answer

To find the power used by one RTL block, query its instance path with `rb phys instance u_cpu`. This adds up the leaf instances under `u_cpu`. To find the power of all instances of a library cell, use `rb phys module DFF_X1`.

The two result sets use `module` differently. In synthesis it is the RTL module name. In power it is the Liberty cell type of a leaf instance, such as `DFF_X1` or `NAND2_X1`. The cell query reports every instance of the selected cell and its combined power.

If the module name exists only in synthesis, the console says so and leaves the power instance list empty. Query the block’s instance path to see its total. [Roll up a hierarchy](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/phys/#roll-up-a-hierarchy) · [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#rb-phys-module-reports-no-power-for-an-rtl-module)

A name can exist in both namespaces, such as an RTL module called `DFF_X1`. `rb phys module` then lists both in `namespaces`, prints a collision note, and reports the module row and the cell instances without adding them together.
