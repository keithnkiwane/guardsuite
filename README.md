# GuardSuite

GuardSuite is a company workspace for three deterministic risk engines:

- **LeakGuard** — billing and revenue-leakage detection
- **KYCGuard** — applicant KYC screening
- **AMLGuard** — alert triage, transfer-network risk, and draft SAR text

Live app: [https://guardsuite.apps.grok.bot](https://guardsuite.apps.grok.bot)

Each company signs in with an email to an isolated workspace with saved runs, analyst decisions, and a hash-chained audit trail. A new sign-in opens a workspace preloaded with the SYNTHETIC DATA samples for LeakGuard, KYCGuard, and AMLGuard. Anonymous sample access is closed.

Public notices: [Privacy policy](https://guardsuite.apps.grok.bot/privacy), [Cookies and browser storage](https://guardsuite.apps.grok.bot/cookies), [Terms of use](https://guardsuite.apps.grok.bot/terms), [Disclaimer](https://guardsuite.apps.grok.bot/disclaimer), and [data requests](https://guardsuite.apps.grok.bot/privacy-request). GuardSuite uses one essential sign-in cookie and stores the cookie choice in the browser. It does not use advertising or analytics cookies. Findings need human review and are not legal or financial decisions.

The commercial flow is free audit first, then a paid pilot. A company can run LeakGuard, KYCGuard, or AMLGuard on a CSV or JSON export and download the executive summary report at no charge. After that report is ready, or from the Pilot and Billing tab, the company can request a $1,000 Single-Engine Pilot or a $1,500 Full GuardSuite Pilot. Submitted requests stay in the workspace and produce a printable invoice billed by Keith Nkiwane, Independent Consultant (ClientForge Systems).

## Architecture

- Web app: FastAPI serves the company workspace, session cookies, and engine APIs.
- Engines: GuardSuite vendors LeakGuard, KYCGuard, and AMLGuard and returns only the metrics those engines compute.
- Storage: SQLite locally, Postgres when `DATABASE_URL` is set.
- MCP server: `python -m guardsuite.mcp` exposes the same engines as Model Context Protocol tools over stdio JSON-RPC 2.0.

Workspace engine routes require a signed-in company session and are rate-limited separately from sign-in. The MCP catalog at `GET /api/mcp/tools` is read-only and lists tool names and schemas.

## Sample data

Built-in samples and the sample workspace use **SYNTHETIC DATA**. Sample numbers reflect synthetic test data, not a live bank or client. KYCGuard watch lists are synthetic invented names, not real sanctions or PEP data.

**Explore with sample workspace** copies a precomputed artifact of the same LeakGuard, KYCGuard, and AMLGuard sample runs, including the three overlap accounts. The request loads those stored engine outputs and does not recompute the samples.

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
| `guardsuite_correlate_engines` | Run the three engines and correlate entities flagged by more than one engine |
| `guardsuite_list_capabilities` | List engines, schemas, and the synthetic-data disclosure |

## Cross-engine correlation

The workspace **Cross-Engine Risk** tab links the latest LeakGuard, KYCGuard, and AMLGuard runs by account ID, customer ID, and normalized name. Three-engine overlaps are listed before two-engine overlaps. LeakGuard dollar exposure is the sum of `estimated_loss_usd` on the matched findings. KYCGuard decisions and reasons, and AMLGuard alert action, score, rule, and network counts, are copied from those engine outputs.

The combined tier is a label, not a new score:

- `CRITICAL` — flagged by all three engines, and AMLGuard returned `ESCALATE` or KYCGuard returned a reject recommendation
- `HIGH` — flagged by all three engines
- `ELEVATED` — flagged by two engines

The sample workspace includes three synthetic overlap accounts, `GS-OVERLAP-01`, `GS-OVERLAP-02`, and `GS-OVERLAP-03`, labelled **SYNTHETIC DATA**. `guardsuite_correlate_engines` accepts `sample=true`, or supplied LeakGuard records, KYC applicants, and AML customer and transaction files.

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
