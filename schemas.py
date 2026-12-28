from typing import List, TypedDict
from pydantic import BaseModel, Field, model_validator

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

# model_validator is the final check for the whole form. Pydantic runs the check when the request arrives.
# if the combination isn't allowed, it returns an error instead of letting the request continue
class FridgeItemCreate(BaseModel):
    name: str = Field(min_length=1)
    quantity: int = Field(default=1, ge=1)
    is_shared: bool = False

    cost_cents: int | None = Field(default=None, gt=0, strict=True)
    participant_ids: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_cost_split(self):
        if self.cost_cents is not None and not self.is_shared:
            raise ValueError("cost can only be added to a shared item")

        if self.cost_cents is not None and not self.participant_ids:
            raise ValueError("choose at least one participant")

        if self.cost_cents is None and self.participant_ids:
            raise ValueError("enter a cost when choosing participants")

        if len(set(self.participant_ids)) != len(self.participant_ids):
            raise ValueError("a participant can only be selected once")

        return self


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


    




