# Genisis

**Genisis** (formerly Protocol_Gemini) is a **Multi-Agent Personal Operating System** designed to act as a proactive, loyal, and autonomous personal staff. It bridges the gap between LLMs and real-world utility using a unique Coordinator-Specialist architecture.

## 🚀 Features

*   **Nexus (Coordinator)**: Analyzes intent and delegates tasks.
*   **Shadow (Memory)**: Persistently tracks user psychology and preferences.
*   **Alfred (Concierge)**: Handles real-world options (dining, travel, shopping).
*   **Cyber (Sysadmin)**: Manages local files and system operations.

## 📋 Prerequisites

*   Python 3.10 or higher
*   A Telegram Bot Token (from [@BotFather](https://t.me/BotFather))
*   One LLM authentication path:
    * API Key for Google Gemini, OpenAI, or Anthropic, or
    * **Official Codex CLI login** (`codex login`) for ChatGPT/Codex subscription-backed use
*   **Google Workspace Credentials** (Optional, for Calendar/Gmail):
    1.  Go to [Google Cloud Console](https://console.cloud.google.com/).
    2.  Create a project and enable **Google Calendar API** and **Gmail API**.
    3.  Go to **Credentials** -> **Create Credentials** -> **OAuth client ID**.
    4.  Select **Desktop App** as the *Application Type*. You can name it "Genisis".
    5.  Download the JSON file, rename it to `credentials.json`, and place it in `src/`.
    6.  OAuth token output is stored in `src/token.json` (auto-generated and gitignored).

## 🛠️ Installation

1.  **Clone or Download** the repository.
2.  **Install Dependencies**:
    ```bash
    pip install -r src/requirements.txt
    ```

## ⚙️ Configuration

### Recommended: Official Codex CLI (ChatGPT/Codex Login, No API Key in Genesis)

If you want Genesis to use the official Codex/ChatGPT login route instead of storing an OpenAI API key in Genesis:

1. Install Codex CLI (official OpenAI Codex CLI) and sign in:
   ```bash
   codex login
   ```
2. Run the Genesis configure wizard (no Telegram bot starts during configure):
   ```bash
   ./genesis configure
   ```
3. Choose:
   - `codex-cli (official Codex CLI / ChatGPT sign-in)`
4. Pick your default model (or press Enter for the suggested default).
5. Run Genesis:
   ```bash
   ./genesis run
   ```

Notes:
- Genesis stores only non-secret config in `.env` for this mode (`LLM_PROVIDER=codex-cli`, `LLM_MODEL`, `CODEX_CLI_BIN`).
- Codex CLI manages its own local authentication state after `codex login`.

### Other configuration paths (API keys / custom OAuth)

1.  **Set up Environment Variables**:
    Open the `.env` file in the root directory and fill in your keys:
    ```ini
    # Genisis Environment Configuration
    LLM_API_KEY=your_llm_api_key_here
    GOOGLE_API_KEY=your_google_api_key_here
    TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
    LLM_PROVIDER=gemini
    LLM_MODEL=gemini-2.0-flash-001
    # Optional: restrict searchable roots for Sysadmin file lookup
    # GENISIS_ALLOWED_ROOTS=/Users/you/Documents,/Users/you/Downloads
    ```

2.  **Run Setup Script (Optional)**:
    You can also run the configuration helper:
    ```bash
    python src/config_manager.py
    ```

## 🛡️ Local Gateway Setup (Optional Advanced Path)

Genesis can authenticate to a **local gateway** via OAuth PKCE. The gateway holds the `OPENAI_API_KEY` and proxies OpenAI requests. Genesis stores only gateway OAuth tokens and never needs the OpenAI API key directly.

This is an API-key proxy pattern (gateway-side key), not the official Codex CLI login path above.

### Warning

- Never paste tokens into chat or commit them to git.
- Gateway tokens are local credentials. Treat them as secrets.
- Keep gateway secrets in `~/.genesis-gateway/.env` (outside the repo).

### Gateway setup (exact order)

1. Install gateway dependencies (local venv, no sudo):
   ```bash
   ./gateway/install_gateway.sh
   ```
2. Create OAuth client registration (must match Genesis redirect URI):
   ```bash
   cd /Users/agnelterrythiburcius/Documents/Projects/Genisis/Protocol_Genesis
   source ./gateway/.venv/bin/activate
   python -m gateway.manage create-client --client-id genesis-cli --redirect-uri http://localhost:8765/callback
   ```
3. Create a local gateway login user:
   ```bash
   python -m gateway.manage create-user --username admin --password 'change-me-now'
   ```
4. Set the OpenAI API key in the **gateway-only** env file:
   - File: `~/.genesis-gateway/.env`
   - Set:
     ```ini
     OPENAI_API_KEY=your_openai_api_key_here
     ```
5. Start the gateway (binds to `127.0.0.1` by default):
   ```bash
   ./gateway/run_gateway.sh
   ```
6. Point Genesis OAuth env variables to the local gateway and run configure:
   ```bash
   source ./scripts/export_openai_codex_oauth_env.sh
   ./genesis configure
   ```
7. Optional auth + proxy test (manual “copy link -> login -> paste redirect URL -> test /v1/models” flow):
   ```bash
   python -m gateway.manage auth-link --client-id genesis-cli --redirect-uri http://localhost:8765/callback --scope "openid profile offline_access"
   # open the printed URL in your browser, log in, copy the redirected URL
   python -m gateway.manage exchange --paste-url "<redirect_url>" --expected-state "<state>" --code-verifier "<verifier>"
   ```

## 🔐 OAuth Setup (CLI Wizard)

Genesis now supports a local configure-time OAuth flow for an `openai-codex` profile using a copy/paste redirect flow (no Telegram involvement).

### Commands

```bash
./genesis configure
./genesis run
```

### OAuth configure flow (`genesis configure`)

1. Select the `openai-codex` profile.
2. Set provider OAuth config via environment variables (endpoints/client details).
   - For local gateway OAuth, `source ./scripts/export_openai_codex_oauth_env.sh`
   - Direct endpoint variables:
   - `GENESIS_OPENAI_CODEX_AUTHORIZATION_URL`
   - `GENESIS_OPENAI_CODEX_TOKEN_URL`
   - `GENESIS_OPENAI_CODEX_CLIENT_ID`
   - Optional: `GENESIS_OPENAI_CODEX_SCOPES`
   - Optional: `GENESIS_OPENAI_CODEX_REDIRECT_URI`
3. Genesis prints an authorization URL (with PKCE + state nonce).
4. Open it in your browser, complete login/consent.
5. Copy the final redirected URL from the browser and paste it into the CLI.
6. Genesis validates `state`, exchanges the code for tokens, and stores credentials locally in:
   - `~/.genesis/credentials/auth-store.json` (chmod `600`)
7. Genesis fetches available models from the configured OpenAI/OpenAI-compatible API (or local gateway proxy), shows a numbered list, and lets you choose a default model.
8. Genesis writes non-secret runtime config to local `.env` (`LLM_PROVIDER`, `LLM_AUTH_PROFILE`, `LLM_MODEL`).

Notes:
- The pasted redirect URL is parsed only in-memory and is not logged or persisted.
- OAuth tokens are stored outside the repo; the local `.env` only stores non-secret runtime profile selection (`LLM_PROVIDER`, `LLM_AUTH_PROFILE`, `LLM_MODEL`).
- When using the local gateway, set `OPENAI_CODEX_BASE_URL=http://127.0.0.1:8787` so Genesis talks to the gateway instead of OpenAI directly.

## 🧪 Dev Agent (Safe Backbone Builder)

Genesis now includes a restricted internal `GenesisDevAgent` for building the future backbone under `core/` safely.

### Safety Model

- Invoked only via Telegram `/dev ...` commands.
- Dev Agent proposes changes as unified diff files in `core/.patches/`.
- Dev Agent can work freely in the `core/` workspace design area, but patch application still goes through explicit command-driven apply steps.
- Patches touching files **outside** `core/` require an additional explicit Telegram confirmation:
  - `APPLY <patch_id>`
  - or `ABORT <patch_id>`
- Dev Agent does **not** have arbitrary shell execution.
- Test execution is whitelisted and time-limited.
- Audit log is written to `core/.audit/dev_agent_audit.jsonl`.

### Commands

- `/dev status`
- `/dev plan <task>`
- `/dev patch <task>`
- `/dev diff <patch_id>` (safe patch preview: files/hunks/stats, no full patch body)
- `/dev test` (run whitelisted core tests on demand)
- `/dev apply <patch_id>`
- `/dev submit <patch_id>` (alias of `/dev apply`)
- `/dev abort <patch_id>`

### Workflow

1. Plan
2. Patch (write `core/.patches/<patch_id>.diff`)
3. Optional preview (`/dev diff <patch_id>`)
4. Test (runs `python -m unittest discover -s core/tests`, optional `pytest core/tests` if present)
5. Report (patch summary + test summary)
6. Await Apply / Abort

### Minimal Example

```text
/dev plan Create core event ledger skeleton
/dev patch Implement EventLedger interface + sqlite schema
/dev diff <patch_id>
/dev apply <patch_id>
```

If the patch touches files outside `core/`, Genesis will ask for:

```text
APPLY <patch_id>
```

or:

```text
ABORT <patch_id>
```

Approval note:
- Telegram round-trip approvals are implemented for Dev Agent patch application (`APPLY` / `ABORT`).
- Arbitrary system commands are still blocked by design; only a small whitelist of read/test commands is allowed.

## ▶️ Usage

To start the system quickly:

```bash
./start_genisis.sh
```

Or run the main script manually:

```bash
./genesis run
```

The system will connect to Telegram and start listening for your messages.
*   **Chat with it**: "I'm hungry, nothing heavy."
*   **Ask for help**: "Find my resume in Documents."
*   **Secure file send flow**: Genisis now asks for explicit `CONFIRM` before sending files.
*   **Let it be proactive**: Shadow will monitor interactions and update your profile in `memory/user_psychology.json`.

## 📂 Project Structure

*   `src/`: Core logic and agent engines.
*   `roles/`: Markdown definitions for each agent's personality.
*   `memory/`: JSON storage for long-term user data.
*   `logs/`: Chat history and debugging logs.
*   `project_use_cases.md`: Detailed breakdown of capabilities.
*   `agent_use_cases.md`: Example scenarios for each agent.

---
*Powered by Gemini/OpenAI/Anthropic via configurable provider routing.*
