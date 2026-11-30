from fastapi import FastAPI

app=FastAPI()

@app.post("/health")
def hello():
    return "All fine Boss!"