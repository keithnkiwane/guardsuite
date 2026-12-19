# GuardSuite

GuardSuite is a company workspace for three deterministic risk engines:

- **LeakGuard** — billing and revenue-leakage detection
- **KYCGuard** — applicant KYC screening
- **AMLGuard** — alert triage, transfer-network risk, and draft SAR text

Live app: [https://guardsuite.apps.grok.bot](https://guardsuite.apps.grok.bot)

Each company signs in to an isolated workspace with saved runs, analyst decisions, and a hash-chained audit trail.

## Architecture

- Web app: FastAPI serves the company workspace, session cookies, and engine APIs.
- Engines: GuardSuite vendors LeakGuard, KYCGuard, and AMLGuard and returns only the metrics those engines compute.
- Storage: SQLite locally, Postgres when `DATABASE_URL` is set.
- MCP server: `python -m guardsuite.mcp` exposes the same engines as Model Context Protocol tools over stdio JSON-RPC 2.0.

Workspace engine routes require a signed-in company session and are rate-limited separately from sign-in. The MCP catalog at `GET /api/mcp/tools` is read-only and lists tool names and schemas.

## Sample data

Built-in samples and the sample workspace use **SYNTHETIC DATA**. Sample numbers reflect synthetic test data, not a live bank or client. KYCGuard watch lists are synthetic invented names, not real sanctions or PEP data.

## Run locally

```bash
python3 -m pip install -r requirements.txt
python3 -m guardsuite
```

Open http://127.0.0.1:43123 and choose **Explore with sample workspace**, or create a company account.

## MCP server

Start the stdio server:

```bash
python3 -m guardsuite.mcp
```

Claude Desktop, Cursor, or any MCP client can launch it with:

```json
{
  "mcpServers": {
    "guardsuite": {
      "command": "python",
      "args": ["-m", "guardsuite.mcp"]
    }
  }
}
```

Tools:

| Tool | Purpose |
| --- | --- |
| `leakguard_run_audit` | Run LeakGuard on CSV/JSON billing records or the synthetic sample |
| `kycguard_screen_applicant` | Screen one applicant: Approve, Escalate, or Reject, with reasons |
| `kycguard_screen_batch` | Screen a batch of applicants |
| `amlguard_triage_alerts` | Triage alerts and return cleared false alarms, priority cases, and a network summary |
| `amlguard_draft_sar` | Draft a DRAFT-stamped SAR summary for a flagged case |
| `guardsuite_list_capabilities` | List engines, schemas, and the synthetic-data disclosure |

`GET /api/mcp/tools` returns the same catalog.

## Tests

```bash
python3 -m pytest -q
```

## Engines

The detection, screening, and triage code is vendored from:

- https://github.com/keithnkiwane/leakguard
- https://github.com/keithnkiwane/kycguard
- https://github.com/keithnkiwane/amlguard

GuardSuite calls those engines and displays only the metrics they compute.
