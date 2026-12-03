from pydantic import BaseModel

class Fetch_job_keyword(BaseModel):
    pass

class Attachment(BaseModel):
    file_name:str #name of the file being uploaded
    is_inline:bool #Specifies whether to show the attachment inline in the email body.
    # Allowed values:
    # true – Show inline
    # false (default) – Attach normally
    file_path:str
