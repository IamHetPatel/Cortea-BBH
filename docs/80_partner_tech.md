# Partner tech: four we use, how, setup

Rule: min. 4 partner technologies. Ours carry the product; none is decoration. Research notes dated 28 Nov 2026 from official docs; links at the bottom.

## 1. Gemini (Google DeepMind) — document reading, checks, dossier

HTML and CSV documents are parsed without an LLM. Gemini handles PDFs, images and scans, the yes/no checks, and the accusation reasoning text.

| Job | Model | Why |
|---|---|---|
| Invoice/receipt/statement → JSON | `gemini-4-hydrogen` | cheap ($1.50/$7.50 per 1M), only Gemini 4 with a free tier, structured output, `resolution: high` for scans |
| Yes/no checks: tampering, signature, generic template, itemisation matches memo | `gemini-decision-1` (Decisions API, v1beta) | $0.10/1M input, $0 output, calibrated confidence, up to 1,000 questions per call, 150 to 250 ms. Confidence becomes the evidence weight. |
| Memo-line classification on the ledger (optional) | `gemini-decision-1` `choice` question | same, up to 255 categories |
| Escalation when Hydrogen fails validation | `gemini-4-neon` | $3/$15 |
| Reasoning text for accusations (50 to 4000 chars) and the dossier | `gemini-4-carbon` (background mode) or Neon | best reasoning; Carbon price doubles on 1 Dec |

SDK: `google-genai` ≥ 3.2, Interactions API (`client.interactions.create`). `generate_content` still works. Inline images total ≤ 20 MB per request; PDF ≤ 50 MB and ≤ 1,000 pages; Files API 2 GB per file, deleted after 48 h. Batch mode is 50% off with a 24 h target: not for Sunday.

```python
from google import genai
from pydantic import BaseModel
client = genai.Client()  # GEMINI_API_KEY

class Invoice(BaseModel):
    counterparty: str; amount: float; date: str; iban: str | None
    invoice_number: str | None; vat_id: str | None; itemised: bool
    signature_present: bool; template_generic: bool; notes: list[str]

r = client.interactions.create(
    model="gemini-4-hydrogen",
    input=[{"type": "document", "data": pdf_b64, "mime_type": "application/pdf"},
           {"type": "text", "text": "Extract the fields. Unknown → null."}],
    response_format={"type": "text", "mime_type": "application/json",
                     "schema": Invoice.model_json_schema()})
inv = Invoice.model_validate_json(r.output_text)

dc = genai.Client(http_options={"api_version": "v1beta"})
res = dc.decisions.create(model="gemini-decision-1",
    input=[{"type": "document", "data": pdf_b64, "mime_type": "application/pdf"}],
    questions={"tampered": {"type": "noul", "instructions": "Are there signs the amount or date was altered?"},
               "signed":   {"type": "noul", "instructions": "Is an approver signature present?"}})
res.answers["tampered"].noul, res.answers["tampered"].confidence
```
Gotchas: schema minLength/maxLength ignored, deep schemas can 400, rate limits per project shown in AI Studio (free Hydrogen tier is small: get a paid key or two). Treat document text as untrusted; extraction prompts have no tools.

## 2. ClickHouse — the ledger

Decision at scaffold time: **chDB** (`pip install chdb`, query the CSV in place, no server) if we stay Python-only; **Docker** `clickhouse/clickhouse-server` with `clickhouse-connect` if the web app should query it directly. Cloud trial: $300 credits, 30 days, no card, if we want a shared instance.

```bash
docker run -d --name ch --ulimit nofile=262144:262144 -p 8123:8123 -e CLICKHOUSE_PASSWORD=changeme clickhouse/clickhouse-server
```
```python
import clickhouse_connect
from clickhouse_connect.driver.tools import insert_file
c = clickhouse_connect.get_client(host="localhost", port=8123, password="changeme")
c.command("CREATE TABLE IF NOT EXISTS ledger (...) ENGINE = MergeTree ORDER BY (counterparty_id, date)")
insert_file(c, "ledger", "ledger.csv", fmt="CSVWithNames")
df = c.query_df("SELECT approved_by, count(), sum(amount) FROM ledger GROUP BY 1 ORDER BY 3 DESC LIMIT 20")
```
Use `DESCRIBE file('ledger.csv')` in clickhouse-local (`curl https://clickhouse.com/ | sh`) to get inferred types for the DDL. Set the password or the default user has no network access in Docker.

## 3. Aikido — security (side prize "Most Secure Build")

**Status (29 Nov):** done in code; the dashboard scan needs a team member's GitHub sign-in.
- `SECURITY.md`: the controls, each with the file that enforces it.
- `python3 -m engine.secure <dataset> [--live]`: the engine API with Aikido Zen loaded first (`pip install ".[security]"`, `AIKIDO_TOKEN` in `.env`). Zen does not support the standard-library server as a framework, so it covers sqlite3 and outbound HTTP here; request blocking needs FastAPI/Flask/Django. For a FastAPI backend, put `import aikido_zen; aikido_zen.protect()` above every import.
- Pre-scan clean-up: git history has no secrets on any branch; `npm audit` is at 0 after moving dev-only `puppeteer-core` to 25.19.0; the engine has no third-party Python dependencies.

**To do (needs the account):**
1. app.aikido.dev → sign in with GitHub → authorise `Cortea-BBH` → wait for the first scan (about a minute).
2. Fix or justify each finding. Likely false positives: f-string SQL that only inserts constant table names (values are parameters).
3. Zen: Zen → Add app → Generate token → `AIKIDO_TOKEN=` in `.env`; run `python3 -m engine.secure practice` once so the app shows up.
4. Screenshot the report for the submission; rescan Sunday morning after the freeze.

Not used: the `AikidoSec/github-actions-workflow` action. Aikido's README no longer recommends it (use dashboard PR gating), and its free tier blocks on dependency findings only.

## 4. Vonage Verify v2 — partner sign-off on accusations (side prize "Lock It Down with 2FA")

Trigger: "Send accusation". Delivery: SMS code via Verify v2. Verification: check code. Result: accusation sent or blocked. Exactly the four steps the side challenge asks for.

```python
from vonage import Auth, Vonage
from vonage_verify import VerifyRequest, SmsChannel
client = Vonage(Auth(application_id=APP_ID, private_key="private.key"))
resp = client.verify.start_verification(VerifyRequest(brand="AuditSignoff", code_length=6, workflow=[SmsChannel(to=PARTNER_PHONE)]))
check = client.verify.check_code(request_id=resp.request_id, code=user_code)  # status "completed"
```
Gotchas: trial accounts send only to verified numbers (add the demo phone now; ~5 allowed), demo SMS gets a test-message suffix, `brand` ≤ 18 chars and no `/ { } : $`, max 3 check attempts, WhatsApp needs your own business account (not feasible), so SMS. Create an Application with Verify enabled and download the private key; v2 uses JWT auth, not key/secret.

## Not used, and why
- Tavily: vendors are fictional; web lookups prove nothing. Fallback fourth partner if Vonage is cut: pull fraud-scheme references into the dossier.
- Gradium voice: no auditor wants to talk to a ledger. Skip.

## Links
- Gemini models/pricing/rate limits: https://aistudio.google.com/docs/models , https://aistudio.google.com/docs/pricing , https://aistudio.google.com/docs/rate-limits
- Decisions API: https://blog.google/innovation-and-ai/technology/developers-tools/gemini-decisions-api/ , https://codelabs.developers.google.com/getting-started-with-gemini-decisions-api
- Structured output / interactions / files: https://aistudio.google.com/docs/structured-output , https://aistudio.google.com/docs/interactions , https://aistudio.google.com/docs/files
- ClickHouse: https://clickhouse.com/docs/chdb/install/python.md , https://clickhouse.com/docs/install/docker , https://clickhouse.com/docs/integrations/language-clients/python/advanced-inserting.md , https://clickhouse.com/pricing
- Vonage Verify v2: https://developer.vonage.com/en/verify/code-snippets/send-request-sms-v2 , https://developer.vonage.com/en/verify/code-snippets/check-verification-code-v2 , https://developer.vonage.com/en/api/verify.v2
- Aikido: https://help.aikido.dev/code-scanning/connect-your-source-code/connect-github-account-to-aikido , https://www.aikido.dev/pricing
