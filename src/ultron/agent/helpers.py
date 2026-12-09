from langchain_deepseek import ChatDeepSeek
import os
def create_llm(model, temperature: int = 0):
    api_key =  os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise ValueError("DEEPSEEK_API_KEY environment variable not set")

    llm = ChatDeepSeek(
        model=model,
        temperature=temperature,
        api_key=api_key
    )
    return llm
