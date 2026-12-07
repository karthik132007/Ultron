
from langchain.tools import tool
from ultron.core_engine.fetching_engine.greenhouse.main import fetch_filtered

@tool('get_greenhouse_listings',description='Get listings from Greenhouse for companies in companies.json. Listings will go through a deduplication and normalization process.')
def get_greenhouse_listings():
    return fetch_filtered()
