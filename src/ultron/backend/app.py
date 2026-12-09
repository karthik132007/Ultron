from fastapi import FastAPI
from .api.jobs import
app=FastAPI()

@app.post("/health")
def hello():
    return "All fine Boss!"

app.include_router()