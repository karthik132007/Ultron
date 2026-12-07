from pathlib import Path

from pydantic import BaseModel, model_validator

class Fetch_job_keyword(BaseModel):
    pass

class Attachment(BaseModel):
    file_name: str | None = None  # name of the file being uploaded
    is_inline: bool = False  # Specifies whether to show the attachment inline in the email body.
    # Allowed values:
    # true – Show inline
    # false (default) – Attach normally
    file_path: str

    @model_validator(mode="after")
    def default_file_name(self):
        if not self.file_name:
            self.file_name = Path(self.file_path).name
        return self
