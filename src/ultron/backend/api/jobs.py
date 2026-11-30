from fastapi import FastAPI, APIRouter

router = APIRouter()

@router.post("/fetch_jobs")
def fetch_jobs():
    pass