import os
import httpx

from .auth import get_access_token
from ultron.backend.models import Attachment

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

async def get_fresh_n(account_id,limit: int,folder_id):
    """return new n emails. !returns emails list not actual email or body"""
    token = await get_access_token()

    params = {
        "folderId": folder_id,
        "start": 1,
        "limit": limit,
        "sortBy": "date",
        "sortorder": "false",
        "status": "all"
    }

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            f"{os.environ['ZOHO_MAIL_URL']}/api/accounts/{account_id}/messages/view",
            headers={
                "Authorization": f"Zoho-oauthtoken {token}"
            },
            params=params
        )

        response.raise_for_status()
        if response.status_code == 200:
            return response.json()["data"]
        else:
            raise Exception(f"Failed to get emails: {response.text}")


async def get_email_body(account_id,message_id,folder_id):
    """return email body"""
    token = await get_access_token()

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            f"{os.environ['ZOHO_MAIL_URL']}/api/accounts/{account_id}/folders/{folder_id}/messages/{message_id}/content",
            headers={
                "Authorization": f"Zoho-oauthtoken {token}",
                "Accept": "application/json"
            }
        )
        response.raise_for_status()
        if response.status_code == 200:
            return response.json()["data"]
        else:
            raise Exception(f"Failed to get email body: {response.text}")



async def send_mail(account_id:str,from_address:str,to_address,subject:str,content:str, attachment: Attachment | None = None):
    """send mail with subject, body without attachment"""
    headers = {
        "Authorization": f"Zoho-oauthtoken {await get_access_token()}",
        "Accept": "application/json"
    }
    params = {
        "fromAddress": from_address,
        "toAddress": to_address,
        "subject": subject,
        "content": content
    }
    if attachment:
        new_attachments = [{
            "attachmentPath": attachment.file_path,
            "attachmentName": attachment.file_name
        }]
        params["attachments"] = new_attachments
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{os.environ['ZOHO_MAIL_URL']}/api/accounts/{account_id}/messages",
            headers=headers,
            params=params
        )
        response.raise_for_status()
        if response.status_code == 200:
            return response.json()
        else:
            raise Exception(f"Failed to send email: {response.text}")


# async def send_mail_with_1_attachment(from_address:str,to_address,subject:str,content:str,attachment:Attachment):
#     """send mail with subject, body and 1 attachment"""
#     pass

# No idea to implement this as of now, well see once its deployed and works fine
async def send_mail_without_multiple_attachment(from_address:str,to_address,subject:str,content:str,attachments:list[Attachment]):
    """send mail with subject, body and attachments"""
    pass
