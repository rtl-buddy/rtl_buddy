## Select activity

| Mode and fields | Applied activity |
| --- | --- |
| `mode: static` | No activity command |
| `mode: dynamic` with `activity.saif` | Per-signal SAIF activity |
| `mode: dynamic` with `activity.vcd` | Per-signal VCD activity |
| `mode: dynamic` with no trace | Synthetic toggle rate and static probability, set globally and on the primary inputs |

Choose one trace and set `activity.scope` to the design's instance in it, such as `tb_top/u_dut`. For synthetic activity, use [the default rates or set your own](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#poweryaml). Synthetic values also apply to primary inputs, including those OpenSTA does not time. A `NaN` or infinite total can indicate a clock with no finite period. [Troubleshooting](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#troubleshooting)
