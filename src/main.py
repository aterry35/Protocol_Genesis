import os
import json
import logging
import threading
import time
import asyncio
from typing import Dict, Any

from telegram import Update
from telegram.ext import ApplicationBuilder, ContextTypes, MessageHandler, filters

from llm_engine import LLMClient
from config_manager import ConfigManager
from google_client import GoogleClient
from file_tools import FileTools

# Configuration
src_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(src_dir)

roles_dir = os.path.join(project_root, "roles")
memory_dir = os.path.join(project_root, "memory")
logs_dir = os.path.join(project_root, "logs")
chat_history_file = os.path.join(logs_dir, "chat_history.txt")

# Logging Setup
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

class AgentSystem:
    def __init__(self, provider, api_key, model):
        self.llm = LLMClient(provider=provider, api_key=api_key, model=model)
        self.google = GoogleClient() # Initialize Google Workspace Client
        self.file_tools = FileTools() # Initialize File Tools
        self.ensure_directories()
        self.load_session()

    def ensure_directories(self):
        """Ensure necessary directories exist."""
        for d in [roles_dir, memory_dir, logs_dir]:
            if not os.path.exists(d):
                os.makedirs(d)

    def load_role(self, role_name: str) -> str:
        """Load role definition from markdown file."""
        # Safety: Normalize role name to handle hallucinations
        role_name = role_name.lower().replace(" ", "_")
        if role_name == "the_shadow": role_name = "shadow"
        if role_name == "cyber": role_name = "sysadmin"
        if role_name == "nexus": role_name = "coordinator"

        try:
            with open(os.path.join(roles_dir, f"{role_name}.md"), "r") as f:
                return f.read()
        except FileNotFoundError:
            return f"Error: Role {role_name} not found."

    def log_message(self, sender: str, message: str):
        """Append message to chat history."""
        with open(chat_history_file, "a") as f:
            f.write(f"{sender}: {message}\n")

    def read_chat_history(self) -> str:
        """Read the entire chat history."""
        if not os.path.exists(chat_history_file):
            return ""
        with open(chat_history_file, "r") as f:
            return f.read()

    def _resolve_target_agent(self, command: Dict[str, Any]):
        """Parses and normalizes the target agent from the coordinator command."""
        target_agent = command.get("delegate_to", "").lower().replace(" ", "_").strip()
        args = command.get("args", "")

        # Alias Normalization
        if target_agent == "the_shadow": target_agent = "shadow"
        if target_agent == "cyber": target_agent = "sysadmin"
        if target_agent == "alfred": target_agent = "concierge"
        if target_agent == "nexus": target_agent = "coordinator"

        # Safety Override: Reroute file commands mistakenly sent to Shadow
        if target_agent == "shadow" and any(k in args.lower() for k in ["find", "search", "locate", "file", "retrieve"]):
            logging.info(f"Rerouting file command from Shadow to Sysadmin: {args}")
            target_agent = "sysadmin"
        
        return target_agent, args

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat:
            self.session["chat_id"] = update.effective_chat.id
            self.save_session()
            
        user_message = update.message.text
        self.log_message("User", user_message)

        # Step 1: Coordinator (Nexus)
        coordinator_role = self.load_role("coordinator")
        coordinator_prompt = (
            f"{coordinator_role}\n\n"
            f"User Message: {user_message}\n\n"
            "Output JSON ONLY: {\"delegate_to\": \"agent_name\", \"args\": \"...\"}"
        )
        
        try:
            coordinator_response_raw = self.llm.generate_response(coordinator_prompt, user_message)
            # Basic cleanup for JSON parsing if LLM wraps in markdown
            json_str = coordinator_response_raw.strip()
            if json_str.startswith("```json"):
                json_str = json_str[7:-3].strip()
            elif json_str.startswith("```"):
                json_str = json_str[3:-3].strip()
                
            try:
                command = json.loads(json_str)
            except json.JSONDecodeError:
                # Try to fix loose JSON if possible, or fail
                logging.error(f"JSON Parse Error: {json_str}")
                raise

            target_agent, args = self._resolve_target_agent(command)

            logging.info(f"Coordinator delegated to: {target_agent} with args: {args}")
        except json.JSONDecodeError:
            logging.error(f"Failed to parse Coordinator response: {coordinator_response_raw}")
            await context.bot.send_message(chat_id=update.effective_chat.id, text="System Error: Coordinator failed to route request.")
            return

        # Step 2: Delegate to Agent
        agent_role = self.load_role(target_agent)
        if "Error: Role" in agent_role:
             # Fallback if agent not found
             final_response = f"System Error: Could not load agent {target_agent}."
             await context.bot.send_message(chat_id=update.effective_chat.id, text=final_response)
             return

        final_response = self.llm.generate_response(agent_role, args)
        
        # Check for Sysadmin Command
        if target_agent == "sysadmin":
            try:
                # Cleanup potential markdown
                clean_resp = final_response.strip()
                if clean_resp.startswith("```json"):
                    clean_resp = clean_resp[7:-3].strip()
                elif clean_resp.startswith("```"):
                    clean_resp = clean_resp[3:-3].strip()
                
                if clean_resp.startswith("{"):
                    cmd = json.loads(clean_resp)
                    if cmd.get("action") == "find_file":
                        filename = cmd.get("filename")
                        await context.bot.send_message(chat_id=update.effective_chat.id, text=f"🔍 Searching for '{filename}'...")
                        
                        found_files = self.file_tools.find_file(filename)
                        if found_files:
                            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"✅ Found {len(found_files)} matches. Sending...")
                            for path in found_files:
                                try:
                                    await context.bot.send_document(chat_id=update.effective_chat.id, document=open(path, 'rb'))
                                except Exception as e:
                                    logging.error(f"Failed to send file {path}: {e}")
                                    await context.bot.send_message(chat_id=update.effective_chat.id, text=f"Error sending {path}: {e}")
                            return # Stop here, don't send the JSON text
                        else:
                            final_response = f"❌ I could not find '{filename}' in your home directory."
            except json.JSONDecodeError:
                pass # Not JSON, just normal text
            except Exception as e:
                 logging.error(f"Sysadmin Action Error: {e}")
                 final_response = f"Error executing sysadmin command: {e}"

        self.log_message(target_agent.capitalize(), final_response)
        await context.bot.send_message(chat_id=update.effective_chat.id, text=final_response)

    def load_session(self):
        """Load session data (chat_id) from file."""
        session_file = os.path.join(memory_dir, "session.json")
        if os.path.exists(session_file):
            try:
                with open(session_file, "r") as f:
                    self.session = json.load(f)
            except json.JSONDecodeError:
                self.session = {}
        else:
            self.session = {}

    def save_session(self):
        """Save session data to file."""
        session_file = os.path.join(memory_dir, "session.json")
        with open(session_file, "w") as f:
            json.dump(self.session, f)

    async def send_startup_message(self, application):
        """Sends a proactive welcome message on startup."""
        chat_id = self.session.get("chat_id")
        if not chat_id:
            logging.info("No chat_id found. Waiting for first user interaction.")
            return

        logging.info(f"Sending startup message to chat_id: {chat_id}")
        
        # Generate proactive greeting
        coordinator_role = self.load_role("coordinator")
        prompt = (
            f"{coordinator_role}\n\n"
            "System Context: The system has just restarted/booted up.\n"
            "Task: Generate a short, 1-sentence proactive greeting to the user. "
            "If there were previous file searches, ask if they want to resume. "
            "Be helpful and concise. Do NOT output JSON."
        )
        
        try:
            greeting = self.llm.generate_response(prompt, "System Startup")
            await application.bot.send_message(chat_id=chat_id, text=greeting)
        except Exception as e:
            logging.error(f"Failed to send startup message: {e}")

    def shadow_loop(self):
        """Background thread for Shadow agent."""
        logging.info("Shadow agent started.")
        while True:
            time.sleep(60) # Run every 60 seconds
            try:
                history = self.read_chat_history()
                if not history:
                    continue
                
                # Fetch Google Workspace Data
                calendar_events = self.google.get_upcoming_events()
                unread_emails = self.google.get_unread_emails()
                
                shadow_role = self.load_role("shadow")
                shadow_prompt = (
                    f"{shadow_role}\n\n"
                    f"Chat History:\n{history}\n\n"
                    f"Calendar Events:\n{calendar_events}\n\n"
                    f"Unread Emails:\n{unread_emails}\n\n"
                    "Update memory/user_psychology.json based on this history. "
                    "Also, if there are urgent calendar events or emails, suggest an action to Nexus."
                    "Output the updates in English description of what to change in the JSON, "
                    "or 'NO_UPDATE' if nothing new."
                )
                
                analysis = self.llm.generate_response(shadow_prompt, "Analyze history")
                if "NO_UPDATE" not in analysis:
                     logging.info(f"Shadow Analysis: {analysis}")
                     
            except Exception as e:
                logging.error(f"Shadow loop error: {e}")

if __name__ == '__main__':
    # Initialize Config
    config_manager = ConfigManager()
    config = config_manager.run_setup()
    
    provider = config["provider"]
    api_key = config["api_key"]
    model_name = config["model"]
    telegram_token = config["telegram_token"]

    if not telegram_token or not api_key:
        print("Error: Missing Configuration. Please run again and provide valid keys.")
        exit(1)

    system = AgentSystem(provider=provider, api_key=api_key, model=model_name)

    # Start Shadow Thread
    shadow_thread = threading.Thread(target=system.shadow_loop, daemon=True)
    shadow_thread.start()

    # Start Telegram Bot
    application = ApplicationBuilder().token(telegram_token).post_init(system.send_startup_message).build()
    
    echo_handler = MessageHandler(filters.TEXT & (~filters.COMMAND), system.handle_message)
    application.add_handler(echo_handler)
    
    print(f"System Online ({provider.upper()} - {model_name}). Listening for messages...")
    application.run_polling()
