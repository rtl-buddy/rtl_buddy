## Connect peers

Each browser pane, editor adapter, or command connects to the hub as a client. A client handles its own connection and reconnection.

| Peer | Origin | Transport |
| --- | --- | --- |
| Schematic | `view` | WebSocket `/ws` |
| Graph pane | `graph` | WebSocket `/ws` |
| Coverage pane | `cov` | WebSocket `/ws` |
| Synth+power pane | `phys` | WebSocket `/ws` |
| `rb wave` bridge | `wave` | Line-delimited JSON over TCP |
| Editor adapter | `src` | Line-delimited JSON over TCP |
| `rb hub send` | `cli` | One-shot TCP client |

The hub allows one client for each origin in the table. A second tab for the same app takes over the connection. To use the first tab again, take the connection back there. `rb hub status` lists origins by protocol name (`view`, `graph`, `phys`), and the browser labels the same apps `sch`, `gph`, and `phy`.
