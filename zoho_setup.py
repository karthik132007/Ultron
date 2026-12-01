import os
import httpx
from getpass import getpass
from dotenv import load_dotenv, set_key

load_dotenv(override=True)

code = getpass("Enter fresh Zoho grant code: ").strip()

response = httpx.post(
    f"{os.environ['ZOHO_ACCOUNTS_URL']}/oauth/v2/token",
    data={
        "client_id": os.environ["ZOHO_CLIENT_ID"],
        "client_secret": os.environ["ZOHO_CLIENT_SECRET"],
        "code": code,
        "grant_type": "authorization_code"
    },
    timeout=30
)

response.raise_for_status()
data = response.json()

if "error" in data:
    print("Authentication failed:", data["error"])
elif "refresh_token" in data:
    set_key(".env", "ZOHO_REFRESH_TOKEN", data["refresh_token"])
    print("Authentication successful!")
    print("Refresh token saved to .env")
else:
    print("No refresh token returned.")