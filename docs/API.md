# Prompt Engine — Frontend API Contract

Everything the frontend needs to integrate. You only need the **base URL** below;
the backend handles the database, OpenAI, and all secrets.

## Base URL

| Environment | URL |
|-------------|-----|
| Same network (LAN) | `http://192.168.29.204:8000` |
| Remote (ngrok) | `https://<your-ngrok-subdomain>.ngrok-free.app` |

> Replace with whatever the backend owner gives you. CORS allows any origin, so
> you can call it directly from the browser / your dev server.

Interactive docs: `<base-url>/docs` · OpenAPI spec: `<base-url>/openapi.json`

---

## The endpoint you integrate: `POST /api/v1/engine/process`

This is where the user's prompt goes. Send the text the user typed; get back a
structured analysis + the payload meant for the downstream Router.

### Request body
```jsonc
{
  "user_input": "build me a login page with Tailwind",   // REQUIRED, 1–100000 chars
  "session_id": "user-123-session-abc",                  // optional, your session id
  "history": [                                            // optional, prior turns
    { "role": "user", "content": "earlier message" },
    { "role": "assistant", "content": "earlier reply" }
  ],
  "files": [                                              // optional, workspace files
    { "path": "src/Nav.tsx", "language": "tsx", "content": "export function Nav(){...}" }
  ]
}
```

`role` is one of `user | assistant | system | tool`. For normal chat you only
ever send `user` / `assistant` turns. The minimal valid body is just
`{ "user_input": "hi" }`.

### Success response — `200`
```jsonc
{
  "request_id": "uuid",
  "ingest":        { "prompt_hash": "…", "repaired": false },
  "guardrails":    { "verdict": "safe", "injection_score": 0, "flagged_categories": [], "masked_entities": [] },
  "classification":{ "intent": "BUILD", "tier": "vector", "confidence": 0.93 },
  "enrichment":    { "context_map": "# Nav.tsx …⋮", "files_indexed": 1, "symbols_extracted": 4 },
  "tokens":        { "total_tokens": 412, "budget": 123904, "within_budget": true },
  "payload": {
    "system_prompt": "…",
    "context_map": "…",
    "messages": [ { "role": "system", "content": "…" }, { "role": "user", "content": "…" } ],
    "intent": "BUILD",
    "target_model": "gpt-4o-mini"
  },
  "latency_ms": 320.5
}
```

`intent` is one of: `BUILD | MODIFY | DEBUG | DEPLOY | UNDO | QUESTION | CHAT | UNKNOWN`.

### Blocked response — `422` (guardrails refused the prompt)
When a prompt is abusive or looks like a prompt-injection attempt, the engine
blocks it and returns a **user-friendly message you can show as-is**:
```jsonc
{
  "error": "guardrail_blocked",
  "message": "I'm not able to help with this message because it seems to include language that goes against our content guidelines. Could you rephrase it respectfully and try again?",
  "details": [],
  "request_id": null
}
```
Show `message` directly to the user. Don't show `error`.

### Validation error — `422`
```jsonc
{
  "error": "validation_error",
  "message": "Request payload failed validation.",
  "details": [ { "field": "user_input", "message": "…" } ]
}
```

> Both blocked and validation use HTTP 422 — distinguish them by the `error`
> field (`guardrail_blocked` vs `validation_error`).

---

## Other endpoints (mostly for ops, not the UI)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/engine/health` | Liveness + capability flags |
| POST | `/api/v1/engine/seed` | One-time setup of intent examples (backend owner runs this) |

---

## Minimal integration example (fetch)

```js
async function runPrompt(userInput, history = [], files = []) {
  const res = await fetch(`${BASE_URL}/api/v1/engine/process`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ user_input: userInput, session_id: SESSION_ID, history, files }),
  });
  const data = await res.json();

  if (!res.ok) {
    // guardrail_blocked or validation_error — show data.message to the user
    return { ok: false, message: data.message };
  }
  return { ok: true, intent: data.classification.intent, payload: data.payload };
}
```

## Notes
- `/process` may take **200–800ms** (it can call OpenAI for embeddings + classification). Show a loading state.
- Slash-command prompts (`/deploy`, `/undo`) and clear verbs are instant (no API call).
- Secrets the user pastes (API keys, etc.) are automatically masked before any
  model sees them — you don't need to handle that on the frontend.
