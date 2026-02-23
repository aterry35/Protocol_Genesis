import datetime
import logging
import os

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# If modifying these scopes, delete the file token.json.
SCOPES = [
    'https://www.googleapis.com/auth/calendar',
    'https://www.googleapis.com/auth/gmail.readonly'
]

logger = logging.getLogger("GoogleClient")

class GoogleClient:
    def __init__(self, credentials_path=None, token_path=None):
        self.creds = None
        self.service_gmail = None
        self.service_calendar = None
        script_dir = os.path.dirname(os.path.abspath(__file__))
        self.credentials_path = credentials_path or os.path.join(
            script_dir, "credentials.json"
        )
        self.token_path = token_path or os.path.join(script_dir, "token.json")
        
        self.authenticate()

    def authenticate(self):
        """Authenticates the user and creates service objects."""
        if os.path.exists(self.token_path):
            self.creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)
        
        # If there are no (valid) credentials available, let the user log in.
        if not self.creds or not self.creds.valid:
            if self.creds and self.creds.expired and self.creds.refresh_token:
                try:
                    self.creds.refresh(Request())
                except Exception as e:
                    logger.error(f"Error refreshing token: {e}")
                    self.creds = None
            
            if not self.creds:
                if not os.path.exists(self.credentials_path):
                    logger.warning(f"No {self.credentials_path} found. Google Workspace features disabled.")
                    return

                try:
                    flow = InstalledAppFlow.from_client_secrets_file(
                        self.credentials_path, SCOPES)
                    self.creds = flow.run_local_server(port=0)
                    
                    # Save the credentials for the next run
                    with open(self.token_path, 'w') as token:
                        token.write(self.creds.to_json())
                    try:
                        os.chmod(self.token_path, 0o600)
                    except OSError:
                        logger.warning("Could not set secure permissions on %s", self.token_path)
                except Exception as e:
                     logger.error(f"Error during OAuth flow: {e}")
                     return

        try:
            self.service_calendar = build('calendar', 'v3', credentials=self.creds)
            self.service_gmail = build('gmail', 'v1', credentials=self.creds)
            logger.info("Google Services authenticated successfully.")
        except HttpError as err:
            logger.error(f"Error creating services: {err}")

    def get_upcoming_events(self, max_results=5):
        """Gets the next few events from the user's primary calendar."""
        if not self.service_calendar:
            return "Calendar service not available."

        try:
            now = datetime.datetime.utcnow().isoformat() + 'Z'  # 'Z' indicates UTC time
            events_result = self.service_calendar.events().list(
                calendarId='primary', timeMin=now,
                maxResults=max_results, singleEvents=True,
                orderBy='startTime').execute()
            events = events_result.get('items', [])

            if not events:
                return "No upcoming events found."

            event_list = []
            for event in events:
                start = event['start'].get('dateTime', event['start'].get('date'))
                summary = event.get('summary', 'No Title')
                event_list.append(f"- {start}: {summary}")
            
            return "\n".join(event_list)

        except HttpError as error:
            logger.error(f"An error occurred in Calendar API: {error}")
            return f"Error fetching events: {error}"

    def get_unread_emails(self, max_results=5):
        """Gets unread emails from the user's inbox."""
        if not self.service_gmail:
            return "Gmail service not available."

        try:
            results = self.service_gmail.users().messages().list(
                userId='me', labelIds=['INBOX', 'UNREAD'], maxResults=max_results).execute()
            messages = results.get('messages', [])

            if not messages:
                return "No unread messages."

            email_list = []
            for msg in messages:
                txt = self.service_gmail.users().messages().get(
                    userId='me', id=msg['id'], format='metadata', 
                    metadataHeaders=['Subject', 'From']).execute()
                
                headers = txt.get('payload', {}).get('headers', [])
                subject = next((h['value'] for h in headers if h['name'] == 'Subject'), 'No Subject')
                sender = next((h['value'] for h in headers if h['name'] == 'From'), 'Unknown Sender')
                
                email_list.append(f"- From {sender}: {subject}")

            return "\n".join(email_list)

        except HttpError as error:
            logger.error(f"An error occurred in Gmail API: {error}")
            return f"Error fetching emails: {error}"

    def create_event(self, summary, start_time, end_time=None):
        """Creates a new event in the primary calendar."""
        if not self.service_calendar:
            return "Calendar service not available."

        try:
            # Clean up the input
            start_time = start_time.upper().strip()
            
            # Simple Relative Date Resolution
            now = datetime.datetime.now()
            if start_time.startswith("TOMORROW"):
                # Expecting TOMORROWT14:00:00...
                tomorrow = now + datetime.timedelta(days=1)
                date_str = tomorrow.strftime('%Y-%m-%d')
                # Replace TOMORROW with YYYY-MM-DD
                start_time = start_time.replace("TOMORROW", date_str)
            elif start_time.startswith("TODAY"):
                date_str = now.strftime('%Y-%m-%d')
                start_time = start_time.replace("TODAY", date_str)

            # Parse start time (expecting ISO format string or similar, but let's assume ISO for now)
            # If start_time is just "2023-10-27T10:00:00", we ensure it has timezone or Z
            if 'T' in start_time and ('+' not in start_time and 'Z' not in start_time):
                start_time += 'Z' # Assume UTC if not specified, or let user specify

            start_dt = datetime.datetime.fromisoformat(start_time.replace('Z', '+00:00'))
            
            if not end_time:
                # Default to 1 hour duration
                end_dt = start_dt + datetime.timedelta(hours=1)
                end_time = end_dt.isoformat()
            else:
                 if 'T' in end_time and ('+' not in end_time and 'Z' not in end_time):
                    end_time += 'Z'

            event = {
                'summary': summary,
                'start': {
                    'dateTime': start_time,
                    'timeZone': 'UTC', # defaulting to UTC for simplicity, or system local
                },
                'end': {
                    'dateTime': end_time,
                    'timeZone': 'UTC',
                },
            }

            event = self.service_calendar.events().insert(calendarId='primary', body=event).execute()
            return f"Event created: {event.get('htmlLink')}"

        except Exception as error:
            logger.error(f"An error occurred creating event: {error}")
            return f"Error creating event: {error}"
