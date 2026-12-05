from ultron.core_engine.fetching_engine.mail.main import get_fresh_n, get_email_body
from ultron.core_engine.fetching_engine.greenhouse.main import fetch_filtered
def start():
    #system gives jobs from greenhouse to agent
    greenhouse_jobs = fetch_filtered()
    #for mail it need browser use as job portals are gui
    mails = get_fresh_n()