## Verification

`verify.command` runs in a copy of each stage tree (`src`, `obf`) and in the unpacked tarball (`pkg`), from the release root, with `RELEASE_ROOT` and `RELEASE_STAGE` set. A stage passes when the command exits 0 and its output matches `verify.pass`. When `verify.compare` is set, the lines it matches must be identical in every stage, so a rename that changes behaviour cannot ship. Logs are in `artefacts/<name>-<version>/verify/`.

The flow also checks that obfuscated files keep their length and lose the renamed identifiers, and that encrypted files contain only their protected envelope. For macro string quotes and token pasting that joins name pieces, see the [workaround](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#rb-release-cannot-obfuscate-token-pasted-macro-names). Under `obfuscation.token-paste: preserve`, the manifest lists protected spellings in `token_paste_preserved`.
