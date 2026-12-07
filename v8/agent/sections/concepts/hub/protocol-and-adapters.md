## Protocol and adapters

| HTTP endpoint | Response |
| --- | --- |
| `GET /models`, `GET /tests` | Models with view status, or runnable testbench views. |
| `GET /view.json?model=NAME`, `GET /view.json?test=NAME` | Build or load a view and make it active. |
| `GET /graph.json` | Graph with saved test results and coverage. Without a graph, returns 404 with a command hint. |
| `GET /cov.json`, `GET /cov/source?path=...` | Same totals as `rb cov summary`, or source named by the model and under the project root. |
| `GET /phy.json`, `GET /phy.json?dir=<project-relative phys_dir>` | Full `rb phys summary` payload for the newest or selected run, plus the run list. An outside path returns 403. A missing manifest returns 404 with a command hint. |
| `GET /healthz` | Liveness. |

Validate adapter messages against the [hub protocol schema](https://github.com/rtl-buddy/rtl-buddy-sch/blob/main/schemas/hub-protocol-v1.json). The schematic, graph, coverage, and area and power panes use origins `view`, `graph`, `cov`, and `phys` over WebSocket `/ws`. The waveform bridge and editor use `wave` and `src` over TCP. The `rb hub send` command uses `cli` over a short-lived TCP connection.

The protocol uses UTF-8 line-delimited JSON over TCP or WebSocket. Send `hello` and read `welcome`, then track `peer_joined` and `bye`. State events go to every peer except their origin. Requests go to the origin that owns the target coordinate system. An absent target returns `not_connected`.
