"""FastAPI backend for controlling Ultron.

The application object lives in :mod:`ultron.backend.app`; this package stays
import-light so database and agent modules can import ``ultron.backend.models``
without starting the HTTP application.
"""
