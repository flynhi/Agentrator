# Agent state detection manifests

`manifests/*.toml` are copied unchanged from herdr
(https://github.com/herdrdev/herdr, `src/detect/manifests/`, commit
fc0f99a5c54e40e60270c4f91c20ebaef03bb924), licensed under the Apache License 2.0
(see `HERDR-LICENSE`). `__init__.py` is a Python port of herdr's manifest engine
(`src/detect/manifest.rs`): rule matching, regions and priorities follow it.

To update: copy newer manifests from herdr and run the connector tests.
