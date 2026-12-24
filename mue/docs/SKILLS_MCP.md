# Agent Skills and MCP clients

The initial integration supports opt-in Agent Skills discovery/activation and
MCP tool clients over **stdio** and **Streamable HTTP**. Both adapters live in
`mue-runtime` and use the existing tool registry, budgets, and durable effect
loop. The pure core and C ABIs are unchanged.

## Client selection

Checked against upstream documentation and crates.io on December 10, 2026:

- **MCP:** the official [Rust SDK (`rmcp`)](https://github.com/modelcontextprotocol/rust-sdk),
  pinned to **3.13.0**. Its Rust 1.88 minimum fits μe's Rust 1.89 baseline.
  Only client/transport features are enabled; μe does not become an MCP server.
  This release includes the fix for
  [unbounded HTTP response buffering](https://rustsec.org/advisories/RUSTSEC-2026-0462.html);
  μe additionally reduces incoming frame/body limits to 1 MiB.
- **Skills:** a small native adapter following the official
  [Agent Skills client guide](https://agentskills.io/client-implementation/adding-skills-support.md)
  and [format specification](https://agentskills.io/specification.md).
  Skills are instruction directories, not a network protocol requiring a client SDK.
  YAML parsing uses maintained, pure-Rust
  [`serde-saphyr` 3.0.0](https://docs.rs/serde-saphyr/3.0.0/serde_saphyr/).
- `agentkit-tool-skills` adds another agent framework and currently requires
  Rust 1.92; `turul-agent-skills` requires 1.94. `agent-skills` 0.4.0 still
  depends on `serde_yml` 0.0.12, covered by
  [RUSTSEC-2025-0068](https://rustsec.org/advisories/RUSTSEC-2025-0068.html).
  These were not added to μe.

## Skills

Nothing is scanned for agent runs unless enabled explicitly:

```sh
mue skills --workspace ./project
mue tools --skills-dir examples/skills
mue ask --skills --workspace ./project "Review the current changes."
mue ask --skills-dir examples/skills "Review the current changes."
mue tool skill '{"name":"code-review"}' --skills-dir examples/skills
```

`mue skills` is a JSON inspection command and itself opts into conventional
discovery. It needs no model configuration. `--skills-dir` is repeatable and
accepts either a skill directory or a root containing skill directories.
Explicit paths are relative to the CLI's current directory.

`--skills` discovers, in increasing precedence:

1. `~/.agents/skills`, then `~/.mue/skills`.
2. Project `.agents/skills`, then `.mue/skills`, from the Git root toward the
   configured workspace (at most 16 ancestor directories).
3. Explicit `--skills-dir` roots, in argument order.

Later matching names override earlier ones and produce diagnostics. Without a
Git root, only the workspace is scanned for project skills. `.claude/skills`
and other client directories can be selected explicitly.

A skill needs `SKILL.md` with YAML `name` and `description`, followed by Markdown.
Names are validated against the format's 64-character constraints. Directory
name mismatches warn but load; malformed/oversized skills are skipped with
diagnostics. Optional format metadata is preserved on activation. Unsupported
frontmatter fields warn and are ignored, except `disable-model-invocation: true`,
which hides the skill entirely from the model.
A higher-precedence opt-out also hides an earlier skill with the same name.

Only metadata appears in the `skill` tool description. Calling
`skill({"name":"code-review"})` loads the instructions and lists supporting
files without reading or running them. Calling
`skill_read({"name":"code-review","path":"references/checklist.md"})`
reads a bounded UTF-8 resource. It supports byte `offset` and `max_bytes`.

`skill_read` can read an explicitly installed skill outside the workspace, but
only inside that skill's canonical directory. Absolute paths, traversal, and
symlink escapes are rejected. General file tools retain their existing
workspace restriction. Skill metadata, including experimental `allowed-tools`,
does **not** grant capabilities or execute scripts.

Bounds: 64 roots, 64 skills, a 12 KiB JSON catalog, 32 KiB per `SKILL.md`,
four scan levels, 1024 directories/4096 entries, and 200 listed resources.
YAML has independent depth, node, event, and alias budgets. Tool results must
fit the host's output limit; partial instruction packages are not returned.

This first integration does not install/download skills, intercept slash
commands, or pin activated instructions outside normal history compaction.
The catalog remains in tool contracts; the model is instructed to reload a
skill when its earlier instructions are no longer visible.

## MCP

MCP configuration is explicitly selected, versioned JSON:

```sh
mue tools --mcp-config examples/mcp/echo/config.json
mue tool mcp_echo_echo '{"message":"Hello"}' --mcp-config examples/mcp/echo/config.json
mue ask --mcp-config examples/mcp/echo/config.json --tools mcp_echo_echo "Echo Hello."
```

The example server uses Python's standard library. Python is a dependency of
that server, not of μe or MCP generally.

```json
{
  "version": 1,
  "servers": {
    "local": {
      "transport": {
        "type": "stdio",
        "command": "your-mcp-server",
        "args": ["--data", "{config_dir}/data"],
        "env": {"SERVICE_TOKEN": "MY_SERVICE_TOKEN"}
      },
      "tools": ["lookup"]
    },
    "remote": {
      "transport": {
        "type": "http",
        "url": "https://your-server.example/mcp",
        "headers_env": {"Authorization": "MCP_AUTHORIZATION"}
      },
      "tools": ["search"]
    }
  }
}
```

`env` maps child variable names to **host environment variable names**, not
literal values. `headers_env` does the same for HTTP headers. For Authorization,
the referenced value is the complete header, for example `Bearer <token>`.
MCP credentials are read from the process environment; `--env-file` remains a
model-provider setting. Do not put secrets in URLs or command arguments.
Credentials are resolved only in the runtime and are not copied into saved
engine configuration. Known model-provider keys are removed from child
environments unless explicitly forwarded.

`{config_dir}` expands to the manifest's canonical directory. Relative command
paths containing a separator resolve there; bare commands resolve using PATH.
Arguments are passed directly, not through a shell. Stdio servers start in the
configured workspace and retain the host user's OS authority. Their stderr is
suppressed; run a failing server independently when diagnosing it.

Stdio servers are shared by agents within the CLI process and stay in their
startup workspace; they do not automatically follow delegated worktrees.
Use explicit repository paths or server-side namespaces for delegated work.
MCP capabilities are external to the native file-tool workspace checks.

Remote tools become `mcp_<server>_<tool>` in μe. Names needing normalization or
shortening receive a stable digest suffix and never exceed 64 characters.
Inspect actual names with `mue tools`. `tools` is an optional remote-name
allowlist; omission installs all discovered tools. The normal `--tools`
allowlist applies afterward to the μe names.

By default every MCP tool has `writes: true` and `idempotent: false`.
Server annotations are hints, not authority to replay calls. A host may pin a
documented contract explicitly:

```json
"contracts": {
  "lookup": {"idempotent": true, "writes": false}
}
```

Do not mark an unsafe write idempotent. μe sends the original call identity,
actor, and operation namespace as vendor `_meta` fields (`mue/call-id`,
`mue/actor`, `mue/operation-namespace`). These do not establish exactly-once
execution or a server-side deduplication contract.

MCP results retain content blocks, structured content, and `isError` as bounded
JSON tool output. The adapter never retries a tool POST or an ambiguous call.
HTTP retries, redirects, SSE reconnect retries, and expired-session POST
replay are disabled. Deadlines/cancellation abandon the SDK request and send
best-effort MCP cancellation. Normal CLI exit waits for bounded connection
cleanup, including owned stdio process-group/job termination.

Bounds: 1 MiB manifests and incoming JSON/SSE/stdio frames, 16 servers,
16 discovery pages, 128 advertised tools per server, 128 installed tools total,
16 KiB tool schemas/descriptions, bounded SDK queues, and four concurrent HTTP
requests per server. Startup/discovery deadlines are capped at 60 seconds;
tool calls use the host's tool deadline and output limit.

The tool registry is fixed for a run. Resume with the same skill roots/MCP
manifest. An `x-mue-capability-id` schema annotation binds skills to their
locations and MCP tools to transport configuration. A changed binding is
rejected before a pending call can dispatch; resolved credential values are
not part of the binding, so normal credential rotation is allowed.
The initial workspace is included in MCP bindings, preventing a resumed
stdio call from silently moving to a different working directory.

This first adapter exposes **tools only**. OAuth login/refresh, MCP resource and
prompt tools, server-driven sampling/roots/elicitation, tasks, multi-round input,
and live registry updates are not implemented. Stdio uses process groups/jobs
for normal cleanup but does not yet use the Unix native-command crash guard;
forced host termination against an uncooperative server needs further work.

Rust hosts use `SkillCatalog::discover/install` and `McpClients::install`.
Keep `McpClients` alive while its registry is in use and call `shutdown().await`
before stopping Tokio, even after an installation/run error. Pure C hosts still
own transport and tool dispatch through [the existing host API](HOST_API.md).
