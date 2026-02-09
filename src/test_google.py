from google_client import GoogleClient

def test():
    print("Initializing Google Client...")
    # This will trigger the browser auth flow if token.json doesn't exist
    client = GoogleClient(credentials_path="src/credentials.json", token_path="src/token.json")
    
    print("\n--- Testing Calendar ---")
    events = client.get_upcoming_events()
    print(events)
    
    print("\n--- Testing Gmail ---")
    emails = client.get_unread_emails()
    print(emails)

if __name__ == "__main__":
    test()
