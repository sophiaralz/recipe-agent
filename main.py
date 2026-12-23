from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from agent import recipe_graph
from auth import create_user, find_user, hash_password, verify_password
from database import get_db, lifespan
from models import FridgeItem, User, RecipeHistory
from schemas import FridgeItemCreate, FridgeItemResponse, FridgeItemUpdate, LoginRequest, RegisterRequest, UserRequest, LocationRequest, ProductSearchRequest
import os
from starlette.middleware.sessions import SessionMiddleware
from dotenv import load_dotenv
from tools import get_kroger_token, geocode_location, find_kroger_locations, find_kroger_products
load_dotenv()

app = FastAPI(title="Recipe Generator", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ["SESSION_SECRET"],
    session_cookie="recipe_session",
    max_age = 60 * 60 * 24 * 7,
    same_site="lax",
    https_only=False
)

@app.get("/")
def health_check():
    return {"status": "ok", "message" : "Backend server is running!"}

@app.post("/api/auth/register")
async def register(
    request: RegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    existing_user = await find_user(db, request.email)

    if existing_user is not None:
        raise HTTPException(status_code=409, detail="Email already exists")

    user = await create_user(
        db = db,
        email = request.email,
        password_hash = hash_password(request.password)
    )
    return {"id": user.id, "email": user.email}

@app.post("/api/auth/login")
async def login(http_request: Request, request: LoginRequest, db: AsyncSession = Depends(get_db)):
    existing_user = await find_user(db, request.email)

    if existing_user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    if not verify_password(request.password, existing_user.password_hash):
        raise HTTPException(status_code = 401, detail = "Invalid email or password")

    http_request.session["user_id"] = existing_user.id
    http_request.session["email"] = existing_user.email

    return {
        "message": "Login successful",
        "id": existing_user.id,
        "email": existing_user.email
    }


@app.post("/api/recipes")
async def generate_recipes(http_request: Request, request: UserRequest, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)

    try:
        result = await db.execute(select(FridgeItem).where(FridgeItem.user_id == user_id))

        fridge_items = [item.name for item in result.scalars().all()]

        initial_state = {
            "fridge_items": fridge_items,
            "user_prompt": request.prompt,
            "search_query": "",
            "raw_search_results": "",
            "final_recipes": []
        }

        final_state = await recipe_graph.ainvoke(initial_state)

        history = RecipeHistory(
            user_id=user_id,
            prompt=request.prompt,
            fridge_snapshot=fridge_items,
            recipes=final_state["final_recipes"]
        )

        db.add(history)
        await db.commit() 
        return {"recipes": final_state["final_recipes"]}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/history")
async def get_history(http_request: Request, db: AsyncSession=Depends(get_db)):
    user_id = get_current_user_id(http_request)

    result = await db.execute(
        select(RecipeHistory).where(RecipeHistory.user_id == user_id).order_by(RecipeHistory.created_at.desc())
    )

    return result.scalars().all()

def get_current_user_id(http_request: Request) -> int:
    user_id = http_request.session.get("user_id")

    if user_id is None:
        raise HTTPException(status_code=401, detail="Login required")

    return user_id


@app.get("/api/auth/me")
async def current_user(http_request: Request):
    user_id = get_current_user_id(http_request)

    return {
        "id": user_id,
        "email": http_request.session.get("email")
    }

@app.get("/api/fridge", response_model=list[FridgeItemResponse])
async def get_fridge(http_request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)

    result = await db.execute(select(FridgeItem).where(FridgeItem.user_id == user_id).order_by(FridgeItem.id))

    return result.scalars().all()
    
@app.post("/api/fridge", response_model=FridgeItemResponse, status_code=201)
async def add_fridge_item(
    request: FridgeItemCreate,
    http_request: Request,
    db: AsyncSession = Depends(get_db)
):
    user_id = get_current_user_id(http_request)

    item = FridgeItem(user_id=user_id, name=request.name.strip(), quantity=request.quantity)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item

@app.patch("/api/fridge/{item_id}", response_model=FridgeItemResponse)
async def update_fridge_item(
    item_id: int,
    request: FridgeItemUpdate,
    http_request: Request,
    db: AsyncSession = Depends(get_db)
):
    user_id = get_current_user_id(http_request)

    result = await db.execute(
        select(FridgeItem).where(FridgeItem.id == item_id, FridgeItem.user_id == user_id)
    )
    item = result.scalar_one_or_none()

    if item is None:
        raise HTTPException(status_code=404, detail="Fridge item not found")

    updates = request.model_dump(exclude_unset=True)

    if "name" in updates:
        name = updates["name"]
        if name is not None:
            name = name.strip()
            if not name:
                raise HTTPException(status_code=422, detail="Name cannot be empty")
            item.name = name

    if "quantity" in updates:
        item.quantity = updates["quantity"]

    await db.commit()
    await db.refresh(item)
    return item


@app.delete("/api/fridge/{item_id}")
async def delete_fridge_item(item_id: int, http_request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)
    result = await db.execute(select(FridgeItem).where(FridgeItem.id == item_id, FridgeItem.user_id == user_id))
    item = result.scalar_one_or_none()

    if item is None:
        raise HTTPException(status_code=404, detail="Fridge item not found")

    await db.delete(item)
    await db.commit()
    return {"detail": "Fridge item deleted"}

@app.post("/api/auth/logout")
async def logout(http_request: Request):
    http_request.session.clear()
    return {"detail": "Logged out"}



from tools import geocode_location

@app.post("/api/location")
async def location_lookup(request: LocationRequest):
    try:
        latitude, longitude = await geocode_location(
            request.city,
            request.state
        )

        locations = await find_kroger_locations(latitude, longitude)
        return {
            "latitude": latitude,
            "longitude": longitude,
            "locations": locations
        }

    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

@app.post("/api/location")
async def location_lookup(request: LocationRequest):
    try:
        latitude, longitude = await geocode_location(request.city, request.state)

        locations = await find_kroger_locations(latitude, longitude)

        return {
            "latitude": latitude,
            "longitude": longitude,
            "locations": locations
        }

    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc



@app.post("/api/products/search")
async def find_products(request: ProductSearchRequest):
    try:
        products = await find_kroger_products(
            location_id=request.location_id,
            ingredient=request.ingredient
        )
        return {
            "ingredient": request.ingredient,
            "location_id": request.location_id,
            "products": products
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(status_code=502, detail="could not search Kroger products") from exc

