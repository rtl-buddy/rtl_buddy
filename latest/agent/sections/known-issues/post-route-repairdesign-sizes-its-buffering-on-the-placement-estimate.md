## Post-route `repair_design` sizes its buffering on the placement estimate

A net can violate the extracted slew or capacitance limit and still look good to the buffering step, which uses placement wire RC. When the electrical round is kept, `pnr.electrical_round_unseen` names these pins. Inspect `post_route_repair.electrical_round.unseen`, then raise `post-route-repair.repair-design.wire-rc` toward the extracted RC or limit wire length during placement. [Electrical repair](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#repair-electrical-violators-after-routing)
