import os
from base64 import b64encode

import httpx
from langchain_community.tools import DuckDuckGoSearchResults
from fastapi import HTTPException

recipe_search_tool = DuckDuckGoSearchResults(max_results=5)

async def get_kroger_token() -> str:
    client_id = os.environ["KROGER_CLIENT_ID"]
    client_secret = os.environ["KROGER_CLIENT_SECRET"]
    base_url = os.environ["KROGER_API_BASE_URL"].rstrip("/")


    credentials = b64encode(
        f"{client_id}:{client_secret}".encode()
    ).decode()

    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(
            f"{base_url}/connect/oauth2/token",
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data = {
                "grant_type": "client_credentials",
                "scope": "product.compact",
            }
        )
    if response.status_code != 200:
        raise HTTPException(status_code=502, detail="could not authenticate with Kroger")

    return response.json()["access_token"]