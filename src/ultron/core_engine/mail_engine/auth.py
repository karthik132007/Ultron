import os
import httpx
from dotenv import load_dotenv

load_dotenv()

async def get_accounts():
    token = await get_access_token()

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            f"{os.environ['ZOHO_MAIL_URL']}/api/accounts",
            headers={
                "Authorization": f"Zoho-oauthtoken {token}"
            }
        )

        response.raise_for_status()
        if response.status_code == 200:
            return response.json()
        else:
            raise Exception(f"Failed to get accounts: {response.text}")

async def get_access_token() -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{os.environ['ZOHO_ACCOUNTS_URL']}/oauth/v2/token",
            data={
                "refresh_token": os.environ["ZOHO_REFRESH_TOKEN"],
                "client_id": os.environ["ZOHO_CLIENT_ID"],
                "client_secret": os.environ["ZOHO_CLIENT_SECRET"],
                "grant_type": "refresh_token"
            }
        )

        response.raise_for_status()
        data = response.json()

        if "access_token" not in data:
            raise RuntimeError(data.get("error"))

        return data["access_token"]

async def get_account_id():
    res = await get_accounts()
    return res["data"][0]["accountId"]
