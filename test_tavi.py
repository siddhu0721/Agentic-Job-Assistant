import os

from dotenv import load_dotenv
from tavily import TavilyClient

load_dotenv()

client = TavilyClient(
    api_key=os.environ["TAVILY_API_KEY"]
)

response = client.search(
    query="AI engineering internships in India",
    max_results=5
)

for result in response["results"]:
    print(result["title"])
    print(result["url"])