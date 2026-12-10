from langchain.agents import create_agent
from .helpers import create_llm
from .prompts import get_system_prompt
from ultron.agent.tools.browser_tools import get_browser_tools
from .tools.mail_tools import fetch_new_mails,send_mail_tool,get_email_body_tool
from .tools.db_tools import db_tools
from ultron.agent.tools.listing_related import get_greenhouse_listings, get_job_listings
from ultron.agent.vision import ScreenshotVisionMiddleware

mail_tools = [fetch_new_mails,send_mail_tool,get_email_body_tool]
browser_tools = get_browser_tools()
listing_tools = [get_greenhouse_listings, get_job_listings]

tools = listing_tools + mail_tools + db_tools + browser_tools


def build_agent(system_prompt: str, tools: list, model=None):
    return create_agent(
        name="Ultron",
        model=model or create_llm("deepseek-flash"),
        system_prompt=system_prompt,
        tools=tools,
        middleware=[ScreenshotVisionMiddleware()],
    )


agent = build_agent(get_system_prompt(), tools)


def invoke_agent(prompt: str):
    if not prompt:
        raise ValueError("Prompt cannot be empty")
    response = agent.invoke({"messages": [{"role": "user", "content": prompt}]})
    if not response:
        raise ValueError("Error generating response")
    return response