import unittest
from unittest.mock import patch

from ultron.backend.models import Attachment
from ultron.agent.tools import mail_tools
from ultron.core_engine.mail_engine import main


class FakeResponse:
    status_code = 200
    text = ""

    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class FakeAsyncClient:
    calls = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/messages/attachments"):
            return FakeResponse({"data": {
                "storeName": "store-1",
                "attachmentPath": "/uploads/report.pdf",
                "attachmentName": "report.pdf"
            }})
        return FakeResponse({"data": "sent"})


class AttachmentTests(unittest.TestCase):
    def test_attachment_defaults_and_model_validation(self):
        attachment = Attachment(file_path="/tmp/report.pdf")
        self.assertEqual(attachment.file_name, "report.pdf")
        self.assertFalse(attachment.is_inline)

        from_dict = Attachment.model_validate({
            "file_path": "/tmp/other.pdf",
            "file_name": "named.pdf",
            "is_inline": True
        })
        from_model = Attachment.model_validate(from_dict)
        self.assertEqual(from_model.file_name, "named.pdf")
        self.assertTrue(from_model.is_inline)

    def test_mail_tools_import_without_network_access(self):
        self.assertTrue(hasattr(mail_tools, "fetch_new_mails"))
        self.assertTrue(hasattr(mail_tools, "send_mail_tool"))
        self.assertTrue(hasattr(mail_tools, "get_email_body_tool"))

    def test_send_mail_uploads_attachment_and_sends_json_payload(self):
        FakeAsyncClient.calls = []
        attachment = Attachment(file_path="/tmp/report.pdf")
        with (
            patch.dict("os.environ", {"ZOHO_MAIL_URL": "https://mail.example.test"}),
            patch("builtins.open", unittest.mock.mock_open(read_data=b"file bytes")),
            patch("ultron.core_engine.mail_engine.helpers.get_access_token", return_value="token"),
            patch("ultron.core_engine.mail_engine.main.get_access_token", return_value="token"),
            patch("ultron.core_engine.mail_engine.helpers.httpx.AsyncClient", FakeAsyncClient),
            patch("ultron.core_engine.mail_engine.main.httpx.AsyncClient", FakeAsyncClient)
        ):
            import asyncio

            result = asyncio.run(main.send_mail(
                account_id="account-1",
                from_address="sender@example.test",
                to_address="recipient@example.test",
                subject="Hello",
                content="Body",
                attachment=attachment
            ))

        self.assertEqual(result, {"data": "sent"})
        upload_url, upload_kwargs = FakeAsyncClient.calls[0]
        self.assertTrue(upload_url.endswith("/api/accounts/account-1/messages/attachments"))
        self.assertEqual(upload_kwargs["content"], b"file bytes")
        self.assertEqual(upload_kwargs["headers"]["Content-Type"], "application/octet-stream")

        send_url, send_kwargs = FakeAsyncClient.calls[1]
        self.assertTrue(send_url.endswith("/api/accounts/account-1/messages"))
        self.assertNotIn("params", send_kwargs)
        self.assertEqual(send_kwargs["json"], {
            "fromAddress": "sender@example.test",
            "toAddress": "recipient@example.test",
            "subject": "Hello",
            "content": "Body",
            "attachments": [{
                "storeName": "store-1",
                "attachmentPath": "/uploads/report.pdf",
                "attachmentName": "report.pdf"
            }]
        })


if __name__ == "__main__":
    unittest.main()