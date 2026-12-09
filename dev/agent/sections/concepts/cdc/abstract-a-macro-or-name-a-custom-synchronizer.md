## Abstract a macro or name a custom synchronizer

Two fields handle cells the analyzer should not look inside.

- `blackbox` lists modules to treat as opaque, such as a memory macro. The crossings into and out of the module are still checked.
- `recognized-syncs` lists instance-path regular expressions for synchronizers the analyzer does not recognize on its own.

```yaml
    blackbox: [sram_sp]
```

Use these only for cells you have checked separately, because the analyzer trusts what you tell it.
