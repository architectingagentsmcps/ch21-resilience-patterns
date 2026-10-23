# Chapter 21 — Reconcile Before Retrying

Persist start intent, reconcile actual Temporal executions and recover bounded read-only jobs across lost acknowledgements and outages.

Standalone `ch21-resilience-patterns`; no previous chapter or shared authoring folder is needed
at runtime. New labs use deterministic reference/control contracts.

## Docker Compose

```bash
cp .env.example .env
# Set a fresh POSTGRES_PASSWORD.
# Chapter 19: independently generate every named issued-principal token.
# Chapter 20: independently generate SYNTHETIC_CANARY (a synthetic marker, never a real secret).
# Generate a value: python3 -c 'import secrets; print(secrets.token_urlsafe(40))'
docker compose up --build -d --wait --wait-timeout 240
docker compose ps -a
```

App: <http://127.0.0.1:8300> — **Chapter lab**.
Swagger: <http://127.0.0.1:8300/api/docs>.
Chapter 21's actual Temporal UI is <http://127.0.0.1:8400>.
Only those UIs are loopback-published; API, PostgreSQL, agents, MCP and engine
gRPC remain private. Each introduced agent/MCP/worker has its own module and
container. The successful ingest seed is expected to exit zero.

Chapter 19's five out-of-band capabilities resolve fictional blue/green
learners, a blue peer, blue instructor and blue service. Paste the appropriate
private value into the UI's masked input; there is no public privileged-token
issuance or client role-selection endpoint. Tokens clear from that input after
resolution and never appear in evidence/screenshots. Protected attempts and
grades are distinct from the public original-data comparison baseline.

For retained rehearsal volumes, reuse the original private environment file:

```bash
docker compose --env-file /absolute/private/ccna-ch21.env up -d
docker compose --env-file /absolute/private/ccna-ch21.env stop
```

Stop retains data. Do not replace a retained PostgreSQL password, copy secrets
into Git/logs/screenshots, or prune other projects.

## Learn and verify

See [workshops and ADRs](docs/sixth-workshop.md) and
[API and end-to-end architecture contracts](docs/sixth-api.md).
Knowledge Base includes specific illustrations/flashcards, architecture,
patterns, formulas, models, code, tools, collapsed glossary and seven questions.

```bash
# Chapter 19 requires its named token environment values for the HTTP script;
# Chapter 20 requires its synthetic marker environment value.
python3 scripts/verify_runtime.py
python3 scripts/verify_chapter.py
docker run --rm -e PYTHONPATH=/app \
  -v "$PWD/tests:/app/tests:ro" \
  -v "$PWD/requirements.txt:/app/requirements.txt:ro" \
  ccna-ch21-python:0.1.0 \
  python -m pytest -q -p no:cacheprovider /app/tests
cd frontend
npm ci
npm run build
# For Chapter 19 export the same issued-token values privately before browser tests.
CHROME_PATH=/absolute/path/to/chrome npm run test:e2e
```

Source-bound evidence is under `docs/evidence/`; screenshots are under
`screenshots/`. Chapter 21 additionally records actual API/worker restart,
native MCP outage/retry and engine outage in `recovery.json`. Its browser
reload reuses the exact locally saved command after controlled acknowledgement
loss. The fault occurs after actual engine acceptance, not a simulated workflow.

## Limits

Original partial CCNA **v1.1 author-draft** data; no full objective coverage,
exam dumps, real-device writes or independent technical approval.
Chapter 19 tests local action/tenant/owner authorization for issued fictional
principals, not real-user identity, credential lifecycle or production IAM.
The rest of the original-data baseline remains public.

Chapter 20 uses original retained malicious-data fixtures, a fixed VLAN task
and an agent-private synthetic marker. No external model receives the notes.
Structural capability separation is not universal prompt-injection detection
or an external-provider privacy audit.

Chapter 21 uses actual Temporal/PostgreSQL with three read-only activities and
at most three attempts each. Only transport failures retry; invalid evidence
fails explicitly. Successful local replay/reconciliation is not general
exactly-once side effects, disaster recovery, encryption or production rollout
qualification. Jobs/attempts have no production retention/deletion policy.

Default `PROPOSAL_MODE=deterministic`; `azure` explicitly enables the shared
baseline proposer using `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`,
`AZURE_OPENAI_API_KEY` and `AZURE_OPENAI_API_VERSION`. Errors never silently
fall back. This neither deploys the app to Azure nor proves live Azure behavior.

## Repository names and existing Docker data

Repository folders use `chNN-...` names. Run Docker Compose from this repository.
The explicit `name:` in `compose.yaml` intentionally stays unchanged when the
folder is renamed, preserving existing containers, networks and PostgreSQL
volumes. Keep the same private environment file and project name when reusing
data; a different `-p` selects a separate project and its resources.
