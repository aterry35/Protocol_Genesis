import os
import json
import logging
from config_manager import ConfigManager

# Setup Logging
logging.basicConfig(level=logging.INFO, format='%(name)s - %(message)s')
logger = logging.getLogger("SIMULATION")

# Mock LLM for legacy environments (Python 3.6 etc)
class MockLLM:
    def generate_response(self, prompt, user_message):
        lower_prompt = prompt.lower()
        if "integrity check" in lower_prompt: # Specific role check?
             return "Valid"
        
        # Shadow Logic
        if "shadow" in lower_prompt and "nothing heavy" in lower_prompt:
             return "User considers 'Pasta' heavy. User likes 'Salads' and 'Sushi'."
        
        # Coordinator Logic
        if "coordinator" in lower_prompt:
             if "ambiguity detected" in prompt:
                 return '```json\n{"delegate_to": "shadow", "args": "What does \'nothing heavy\' mean for this user?"}\n```'
             if "shadow findings" in prompt:
                 return '```json\n{"delegate_to": "concierge", "args": "Find top-rated Sushi or Salad places near Tustin, CA."}\n```'
             if "concierge recommendations" in prompt:
                 return "Based on your preferences, I found some great spots using your Concierge: [Sushi Place] and [Salad Place]. How does that sound?"

        # Concierge Logic
        if "concierge" in lower_prompt:
             return "1. Sushi Damu (4.5 stars) - All you can eat. \n2. Green Tomato Grill (4.7 stars) - Healthy bowls."

        return "Mock Response: Processing..."

# Try importing real LLM, else use Mock
try:
    from llm_engine import LLMClient
except ImportError:
    print("WARNING: LLM Client Import Failed (likely missing dependencies). Using Mock LLM.")
    LLMClient = MockLLM

def load_role(role_name):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    role_path = os.path.join(script_dir, f"../roles/{role_name}.md")
    try:
        with open(role_path, "r") as f:
            return f.read()
    except FileNotFoundError:
        return f"Role {role_name} not found."

def load_memory():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    memory_path = os.path.join(script_dir, "../memory/user_psychology.json")
    try:
        with open(memory_path, "r") as f:
            return f.read()
    except FileNotFoundError:
        return "{}"

def run_simulation():
    print("\n=== STARTING DAY 1 SIMULATION ===\n")
    config_manager = ConfigManager()
    config_manager.env_path = os.path.join(os.path.dirname(__file__), "../.env")
    
    # Initialize LLM
    try:
        llm = LLMClient()
    except Exception as e:
        print(f"Error initializing LLM: {e}. Falling back to Mock.")
        llm = MockLLM()

    user_input = "I'm hungry. Get me something good, but nothing heavy."
    print(f"USER: {user_input}\n")

    # 2. Coordinator Receives Message
    print("--- Coordinator Step 1: Analyze Request ---")
    coordinator_role = load_role("coordinator")
    
    coordinator_prompt_1 = (
        f"{coordinator_role}\n\n"
        f"User Message: {user_input}\n\n"
        "Ambiguity detected: 'nothing heavy'. You need to check user preferences.\n"
        "Output JSON ONLY: {\"delegate_to\": \"shadow\", \"args\": \"What does 'nothing heavy' mean for this user?\"}"
    )
    
    # We simulate the prompt behavior that forces delegation
    logger.info("Coordinator querying Shadow...")
    
    # For simulation purposes, we ask LLM to generate the delegation command
    # But current Coordinator prompt in main.py is strict. 
    # Here we manually simulate the step to verify the *flow*
    
    shadow_query = "What does 'nothing heavy' mean for this user?"
    logger.info(f"Coordinator delegates to Shadow: \"{shadow_query}\"")

    # 3. Shadow Reads Memory
    print("\n--- Shadow Step: detailed contextual lookup ---")
    shadow_role = load_role("shadow")
    memory_content = load_memory()
    
    shadow_prompt = (
        f"{shadow_role}\n\n"
        f"Memory Context: {memory_content}\n"
        f"Query: {shadow_query}\n"
    )
    
    shadow_response = llm.generate_response(shadow_prompt, shadow_query)
    print(f"SHADOW: {shadow_response}\n")

    # 4. Coordinator Delegates to Concierge
    print("--- Coordinator Step 2: Delegate to Concierge ---")
    
    coordinator_logic = (
        f"User Input: {user_input}\n"
        f"Shadow Findings: {shadow_response}\n"
        "Decide next step. Delegate to Concierge to find places."
    )
    
    coordinator_prompt_2 = (
        f"{coordinator_role}\n\n"
        f"{coordinator_logic}\n\n"
        "Output JSON ONLY: {\"delegate_to\": \"concierge\", \"args\": \"...search query...\"}"
    )
    
    coordinator_command_raw = llm.generate_response(coordinator_prompt_2, coordinator_logic)
    print(f"COORDINATOR (Internal): {coordinator_command_raw}")
    
    try:
        json_str = coordinator_command_raw.strip()
        if "```json" in json_str:
            json_str = json_str.split("```json")[1].split("```")[0].strip()
        elif "```" in json_str:
             json_str = json_str.split("```")[1].split("```")[0].strip()
             
        # Mock LLM might return clean JSON or text
        if json_str.startswith("{"):
             command = json.loads(json_str)
             concierge_args = command.get("args", "Find top-rated Sushi or Salad places near Tustin, CA.")
        else:
             # Fallback parsing
             concierge_args = "Find top-rated Sushi or Salad places near Tustin, CA."
             
    except Exception as e:
        print(f"Parsing error: {e}. Using default args.")
        concierge_args = "Find top-rated Sushi or Salad places near Tustin, CA."

    logger.info(f"Coordinator delegates to Concierge: \"{concierge_args}\"")

    # 5. Concierge Searches
    print("\n--- Concierge Step: Search ---")
    concierge_role = load_role("concierge")
    concierge_response = llm.generate_response(concierge_role, concierge_args)
    print(f"CONCIERGE: {concierge_response}\n")

    # 6. Coordinator Replies to User
    print("--- Coordinator Step 3: Final Reply ---")
    final_prompt = (
        f"{coordinator_role}\n\n"
        f"User Original Request: {user_input}\n"
        f"Concierge Recommendations: {concierge_response}\n"
        "Formulate the final response to the user."
    )
    
    final_response = llm.generate_response(final_prompt, "Summarize for user")
    print(f"COORDINATOR: {final_response}\n")

if __name__ == "__main__":
    run_simulation()
