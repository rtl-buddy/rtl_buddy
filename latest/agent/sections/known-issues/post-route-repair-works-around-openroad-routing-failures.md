## Post-route repair works around OpenROAD routing failures

If a round warns `pnr.post_route_eco_unguarded` and then fails with `RSZ-0074`, use `post-route-repair.reroute: full`. The failing ECO round is set aside. Repair rounds use fresh sessions to avoid `DRT-0218`. The flow orders repair and reroute to avoid `RSZ-0074` on split nets and `GRT-0229` when the router receives the same change twice. [Post-route repair](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#post-route-repair-rounds)
