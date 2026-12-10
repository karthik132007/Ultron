from langchain.tools import tool

from ultron.backend.models import Attachment
from ultron.core_engine.mail_engine.auth import get_accounts
from ultron.core_engine.mail_engine.main import (
    get_email_body as get_email_body_engine,
    get_fresh_n,
    send_mail as send_mail_engine,
)


async def _get_default_account() -> dict:
    accounts = await get_accounts()
    return accounts["data"][0]


@tool("fetch_new_N_mails", description="Fetches new mails from a Zoho Mail folder")
async def fetch_new_mails(folder_id: str, n: int = 10):
    """Fetch new emails from the specified folder."""
    account = await _get_default_account()
    return await get_fresh_n(account_id=account["accountId"], limit=n, folder_id=folder_id)


@tool(
    "get_email_body",
    description="Get the full body of an email using the folder_id and message_id returned by fetch_new_N_mails"
)
async def get_email_body_tool(folder_id: str, message_id: str):
    """Fetch the content of a single email."""
    account = await _get_default_account()
    return await get_email_body_engine(
        account_id=account["accountId"],
        message_id=message_id,
        folder_id=folder_id,
    )


# Backwards-compatible alias for callers that used the old name.
get_email_body = get_email_body_tool



@tool("send_mail", description="Send an email, optionally including an attachment")
async def send_mail_tool(
    to_address: str,
    subject: str,
    body: str,
    attachment: Attachment | None = None
):
    """Send an email from the default Zoho account."""
    account = await _get_default_account()
    from_address = account.get("primaryEmailAddress") or account.get("mailboxAddress")
    if not from_address:
        raise ValueError("The default Zoho account has no sender email address")

    return await send_mail_engine(
        account_id=account["accountId"],
        from_address=from_address,
        to_address=to_address,
        subject=subject,
        content=body,
        attachment=attachment
    )