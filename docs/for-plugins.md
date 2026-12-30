# For other plugins

- Service `triage.flags` 1.0: `flags() -> {"<host>/<key>": [{"rule", "text", "since": epoch|null, "notify": bool,
"escalate": bool}]}` and `conflicts() -> {"<host>/<key>": [refs]}`. Never raises.
- Point `triage.sections`, extra lines of `status`: a dict `{"id", "title", "build", "order"?}`. `build(ctx)` gets
  `{"projects": [{"name", "hosts", "cwds", "refs"}], "targets": [str], "now": epoch}` and answers
  `{"per_project": {name: [str]}, "lines": [str], "flags": {name: [str]}}`, every key optional. It has 5 seconds.
  A plugin that contributes does so in its `[entry] node` too, if it has one: `orberad mcp` loads only that.
- Optional: with a service `limits.windows` 1.x, `status` shows a line per tool.
- Journal events: `triage.flagged {"ref", "rule"}` once per flag; `triage.cards {"refs"}` when badges change.
