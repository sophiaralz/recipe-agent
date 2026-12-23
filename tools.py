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


async def geocode_location(city: str, state: str) -> tuple[float, float]:
    address = f"{city}, {state}, USA"

    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": address, "format": "json", "limit": 1},
            headers={"User-Agent": "RecipeAgent/1.0"}
        )
        response.raise_for_status()

    results = response.json()

    if not results:
        raise ValueError("Location not found")

    return float(results[0]["lat"]), float(results[0]["lon"])

async def find_kroger_locations(latitude: float, longitude: float) -> list[dict]:
    token = await get_kroger_token()
    base_url = os.environ["KROGER_API_BASE_URL"].rstrip("/")

    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            f"{base_url}/locations",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json"
            },
            params = {
                "filter.lat.near": latitude,
                "filter.lon.near": longitude,
                "filter.radiusInMiles": 10,
                "filter.limit": 10
            }
        )

    response.raise_for_status()
    return response.json().get("data", [])

async def find_kroger_locations(latitude: float, longitude: float) -> list[dict]:
    token = await get_kroger_token()
    base_url = os.environ["KROGER_API_BASE_URL"].rstrip("/")

    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(f"{base_url}/locations",
                                    headers={
                                        "Authorization": f"Bearer {token}",
                                        "Accept": "application/json"
                                    },
                                    params={
                                        "filter.lat.near": latitude,
                                        "filter.lon.near": longitude,
                                        "filter.radiusInMiles": 10,
                                        "filter.limit": 10
                                    })

        response.raise_for_status()
        payload = response.json()
        return payload.get("data", [])

async def find_kroger_products(location_id: str, ingredient: str) -> list[dict]:
    token = await get_kroger_token()
    base_url = os.environ["KROGER_API_BASE_URL"].rstrip("/")

    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            f"{base_url}/products",
            headers={"Authorization": f"Bearer {token}"},
            params={
                "filter.locationId": location_id,
                "filter.term": ingredient,
                "filter.limit": 10
            }
        )

    response.raise_for_status()
    return response.json().get("data", [])