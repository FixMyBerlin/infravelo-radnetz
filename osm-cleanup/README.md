# OSM cleanup

One folder per cleanup (`<topic>-<yyyy-mm>/`): README, rules, scripts and the task list (a MAID file, or a checklist in a GitHub issue when there are only a few ways). Shared Bun/TypeScript tools for the MAID lists are in [`qa-tools/`](qa-tools/README.md).

## Done cleanups and their checks

- A cleanup is done when its issue is closed. The README of the folder says so in a section "Status".
- The check of a done cleanup keeps running: run its script again with new data (a new processing run or OSM extract). The fixed ways drop out by themselves.
- New hits become a new issue (a new task package), not a reopened old one.
- A check is only retired when its rule no longer applies, for example when the processing no longer reads the tag. The README of the folder then says why.
