import os

import httpx
from ultron.backend.models import Attachment
from .auth import get_access_token

async def upload_attachment(account_id:str,attachment:Attachment):
    """method to upload a single attachment"""
    """https://mail.zoho.in/api/accounts/{accountId}/messages/attachments"""

    """
        curl "https://mail.zoho.in/api/accounts/123456789/messages/attachments?fileName=filename.jpeg&isInline=true' \
        -X POST \
        -H "Accept: application/json" \
        -H "Content-Type: application/json" \
        -H "Authorization:Zoho-oauthtoken *****" \
        --data-binary '@/home/User/Downloads/image1.jpeg'
    """
    file_name = attachment.file_name
    file_path = attachment.file_path
    is_inline = attachment.is_inline

    params = {
        "fileName":file_name,
        "isInline":is_inline
    }
    token = await get_access_token()
    headers = {
        "Authorization":f"Zoho-oauthtoken {token}",
        "Accept": "application/json",
        "Content-Type": "application/octet-stream"
    }

    with open(file_path, "rb") as file:
        content = file.read()

    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"{os.environ['ZOHO_MAIL_URL']}/api/accounts/{account_id}/messages/attachments",
            params=params,
            headers=headers,
            content=content
        )
        response.raise_for_status()
        return response.json()["data"]