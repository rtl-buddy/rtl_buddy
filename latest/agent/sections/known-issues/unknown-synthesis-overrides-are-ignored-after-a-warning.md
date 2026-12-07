## Unknown synthesis overrides are ignored after a warning

If `synth_tool_config.unknown_override` appears, check that the keys in `tool_overrides` use snake case, such as `plugin_path` and `single_unit`. Unknown keys use the default. A block that is not a mapping, or non-Boolean `single_unit` and `best_effort_hierarchy`, fails configuration. [Synthesis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#systemverilog-frontend)
