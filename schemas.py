from typing import List, TypedDict
from pydantic import BaseModel, Field

class Item(BaseModel):
    name: str = Field(description="Name of the item")
    in_fridge: bool = Field(description="True if item is in user's fridge, False if missing")
    quantity: int = Field(description="Quantity of the item")


class LoginRequest(BaseModel):
    email: str = Field(description="User email")
    password: str = Field(description="User password")


class Recipe(BaseModel):
    title: str = Field(description="Title of the recipe")
    source_url: str = Field(description="Link to the web recipe")
    prep_time: str = Field(description="Total preparation or cook time")
    items: List[Item] = Field(description="List of items tagged with fridge status")
    missing_items: List[str] = Field(description="Items the user needs to buy")
    instructions: List[str] = Field(description="Step-by-step instructions")

class RecipeListResponse(BaseModel):
    recipes: List[Recipe]

class UserRequest(BaseModel):
    prompt: str

class AgentState(TypedDict):
    fridge_items: List[str]
    user_prompt: str
    search_query: str
    raw_search_results: str
    final_recipes: List[dict]

class RegisterRequest(BaseModel):
    email: str = Field(description="User email")
    password: str = Field(
        min_length=8,
        description="User password",
    )


class FridgeItemCreate(BaseModel):
    name: str = Field(min_length=1)
    quantity: int = Field(default=1, ge=1)
    is_shared: bool = False


class FridgeItemUpdate(BaseModel):
    name: str | None = None
    quantity: int | None = Field(default=None, ge=1)
    is_shared: bool | None = None

class FridgeItemResponse(BaseModel):
    id: int
    name: str
    quantity: int
    is_shared: bool
    added_by: str
    is_owner: bool


class LocationRequest(BaseModel):
    city: str = Field(min_length=1)
    state: str = Field(min_length=2, max_length=2)


class ProductSearchRequest(BaseModel):
    ingredient: str = Field(min_length=1)
    location_id: str = Field(min_length=1)


class HouseholdJoinRequest(BaseModel):
    code: str = Field(min_length=1)


    




