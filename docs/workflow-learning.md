# Learning reusable workflows

QuickControl already supports named `Act` routines: save a successfully executed
plan with `save_as`, then discover it in `Observe` and replay it with `routine`.
Use these for stable, verified actions with labels and explicit checkpoints. They
are not automatically inferred from a session, and they stop on failure without
retrying. Avoid recording authentication tokens or final submission actions.

For workflows that need judgment, keep a short, searchable local playbook with
the app, starting point, route, observations, and failure recovery. Re-observe
after navigation and verify selections before irreversible actions. Coordinates
are hints tied to a particular window size and zoom, not durable element IDs.

For this machine, the personal index is `~/.codex/memories/computer-use.md`.
That file is local and may include private course navigation; do not publish it.
