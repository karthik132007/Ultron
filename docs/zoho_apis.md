## Email Messages API

| Method Name | Method Type | URL | OAuth Scope | Operation |
|---|---|---|---|---|
| Send an email | POST | `/api/accounts/{accountId}/messages` | `ZohoMail.messages` | CREATE |
| Send an email with attachment | POST | `/api/accounts/{accountId}/messages` | — | CREATE |
| Upload attachments | POST | `/api/accounts/{accountId}/messages/attachments` | — | CREATE |
| Save draft/template | POST | `/api/accounts/{accountId}/messages` | — | CREATE |
| Reply to an email | POST | `/api/accounts/{accountId}/messages/{messageId}` | — | CREATE |
| Get list of emails in a folder | GET | `/api/accounts/{accountId}/messages/view` | — | READ |
| Get list of search results | GET | `/api/accounts/{accountId}/messages/search` | — | READ |
| Get email headers | GET | `/api/accounts/{accountId}/folders/folderId/messages/{messageId}/header` | — | READ |
| Get email content | GET | `/api/accounts/{accountId}/folders/folderId/messages/{messageId}/content` | — | READ |
| Get original message | GET | `/api/accounts/{accountId}/messages/{messageId}/originalmessage` | — | READ |
| Get meta data of an email | GET | `/api/accounts/{accountId}/folders/folderid/messages/{messageId}/details` | — | READ |
| Get attachment info | GET | `/api/accounts/{accountId}/folders/folderId/messages/{messageId}/attachmentinfo` | — | READ |
| Get attachment content | GET | `/api/accounts/{accountId}/folders/{folderId}/messages/{messageId}/attachments/{attachmentId}` | — | READ |
| Download Inline Image | GET | `/api/accounts/{accountId}/folders/{folderId}/messages/{messageId}/inline` | — | READ |
| Mark emails as read | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Mark emails as unread | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Move emails | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Flag emails | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Apply labels to emails | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Remove labels from emails | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Remove all labels from emails | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Archive email | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Unarchive email | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Mark email as spam | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Mark email as not spam | PUT | `/api/accounts/{accountId}/updatemessage` | — | UPDATE |
| Delete email | DELETE | `/api/accounts/{accountId}/folders/{folderId}/messages/{messageId}` | — | DELETE |