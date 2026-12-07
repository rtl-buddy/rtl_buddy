## Reproducing a release

Use the archived manifest and map to verify that a release can be built again from its original commit. The map keeps the published names stable. IEEE-1735 encryption uses a fresh session key on each run, so compare the plaintext digests recorded in the manifest.

Run `rb release --reproduce <manifest>` at the commit recorded in `maps/<version>.json`. It pins names to the archived map, checks each file's plaintext SHA-256, and leaves the archive alone. The manifest also records source hashes and tool versions.
