import os
import httpx
from dotenv import load_dotenv

load_dotenv()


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