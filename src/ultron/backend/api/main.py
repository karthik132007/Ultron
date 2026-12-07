from fastapi import APIRouter
from ultron.agent.agent import invoke_agent

router = APIRouter()

@router.post("/run")
def run():
    invoke_agent()