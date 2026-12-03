## A staged P&R run can differ from a one-session run

Compare at the same `threads:`. A staged run loses resizer state, so a hook that calls `buffer_ports` or `repair_design` can affect later repairs differently. A one-session hook can also see newly created supply ports as signal ports (OpenROAD#11850); the final outputs reclassify them. RTL Buddy sorts supply ports last in the powered netlist and abstract Liberty, or warns `pnr.supply_order_unverified` if it cannot verify the order. Without `rcx-rules`, restored route guides can omit pins (`EST-0026`) and change the final slack.
