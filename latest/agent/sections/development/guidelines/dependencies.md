## Dependencies

Required Python dependencies install with RTL Buddy. Integrated tools are chosen by a workflow. Projects select pluggable tools through a supported interface. Curated pluggable tools also have tool-specific handling. Keep required Python dependencies minimal and use optional tools for feature-specific functionality.

For every external tool, update `docs/install.md`, `src/rtl_buddy/tool_manifest.py`, and `tests/test_tool_manifest.py` together. Keep `used_by`, optional status, minimum version, detector, install hint, and notes aligned. Document:

- the command or feature that needs it;
- whether it is integrated, pluggable, or pluggable curated;
- any required version or fork;
- optional sub-dependencies such as coverage, rendering, or notebook extras;
- the concept page that explains build or setup details.
- the `rb tool-check --explain <tool>` recovery hint.

Update [Tool Dependency Check](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tool-check/) when manifest behavior changes.
