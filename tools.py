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
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            params={
                "filter.locationId": location_id,
                "filter.term": ingredient,
                "filter.limit": 10
            }
        )

    response.raise_for_status()
    products = response.json().get("data", [])

    return [normalized for product in products if (normalized := normalize_kroger_product(product)) is not None]


def normalize_kroger_product(product: dict) -> dict | None:
    # treats LOW, HIGH, or MODERATE as in stock. Only returns products with no inventory field or explicitly unavailable status as out of stock
    items = product.get("items", [])
    if not items:
        return None

    item = items[0]
    stock_level = item.get("inventory", {}).get("stockLevel")


    if stock_level not in {"LOW", "MODERATE", "HIGH"}:
        return None

    price = item.get("price", {}).get("regular")

    if price is None:
        return None

    product_page_uri = product.get("productPageURI")

    buy_url = (
        f"https://www.kroger.com{product_page_uri}"
        if product_page_uri
        else None
    )

    image_url = None

    for image in product.get("images", []):
        if image.get("perspective") == "front":
            sizes = image.get("sizes", [])
            image_url = next((size["url"] for size in sizes if "url" in size), None)
            break

    return {
        "name": product.get("description"),
        "price": price,
        "size": item.get("size"),
        "availability": "in_stock",
        "stock_level": stock_level,
        "product_id": product.get("productId"),
        "buy_url": buy_url,
        "image_url": image_url
    }