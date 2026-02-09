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
*   API Key for Google Gemini (Recommended), OpenAI, or Anthropic.
*   **Google Workspace Credentials** (Optional, for Calendar/Gmail):
    1.  Go to [Google Cloud Console](https://console.cloud.google.com/).
    2.  Create a project and enable **Google Calendar API** and **Gmail API**.
    3.  Go to **Credentials** -> **Create Credentials** -> **OAuth client ID**.
    4.  Select **Desktop App** as the *Application Type*. You can name it "Genisis".
    5.  Download the JSON file, rename it to `credentials.json`, and place it in `src/`.

## 🛠️ Installation

1.  **Clone or Download** the repository.
2.  **Install Dependencies**:
    ```bash
    pip install -r src/requirements.txt
    ```

## ⚙️ Configuration

1.  **Set up Environment Variables**:
    Open the `.env` file in the root directory and fill in your keys:
    ```ini
    # Genisis Environment Configuration
    GOOGLE_API_KEY=your_google_api_key_here
    TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
    LLM_PROVIDER=gemini
    LLM_MODEL=gemini-3-pro-preview
    ```

2.  **Run Setup Script (Optional)**:
    You can also run the configuration helper:
    ```bash
    python src/config_manager.py
    ```

## ▶️ Usage

To start the system quickly:

```bash
./start_genisis.sh
```

Or run the main script manually:

```bash
python src/main.py
```

The system will connect to Telegram and start listening for your messages.
*   **Chat with it**: "I'm hungry, nothing heavy."
*   **Ask for help**: "Find my resume in Documents."
*   **Let it be proactive**: Shadow will monitor interactions and update your profile in `memory/user_psychology.json`.

## 📂 Project Structure

*   `src/`: Core logic and agent engines.
*   `roles/`: Markdown definitions for each agent's personality.
*   `memory/`: JSON storage for long-term user data.
*   `logs/`: Chat history and debugging logs.
*   `project_use_cases.md`: Detailed breakdown of capabilities.

---
*Powered by Google Gemini 3.0 Pro*
