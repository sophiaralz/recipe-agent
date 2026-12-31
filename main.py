from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from agent import recipe_graph
from auth import create_user, find_user, hash_password, verify_password
from database import get_db, lifespan
from models import FridgeItem, HouseholdInvite, User, RecipeHistory, Household, Expense, ExpenseShare, Repayment
from schemas import FridgeItemCreate, FridgeItemResponse, FridgeItemUpdate, LoginRequest, RegisterRequest, UserRequest, LocationRequest, ProductSearchRequest, HouseholdJoinRequest
import os
from starlette.middleware.sessions import SessionMiddleware
from dotenv import load_dotenv
from tools import get_kroger_token, geocode_location, find_kroger_locations, find_kroger_products
from datetime import datetime, timedelta
import hashlib
import secrets

load_dotenv()

app = FastAPI(title="Recipe Generator", lifespan=lifespan)

# middleware - code that runs around requests and responses automatically, before and after route functions

# CORSMiddleware - controls which browser-based frontends are allowed to make requests to the backend. In the setup, it allows the frontend at http://127.0.0.1:3000 and 
# permits it to send cookies

# lets frontend at http://127.0.0.1:3000 to make requests to the backend, even though they use different ports
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

#SessionMiddleware enable http_request.session and connects it to the recipe_session cookie. 
# It lets the app remember a user between requests. It's about remembering login state. 

# enables http_request.session in user's routes and connects it to a browser cookie
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ["SESSION_SECRET"],
    session_cookie="recipe_session",
    max_age = 60 * 60 * 24 * 7,
    same_site="lax",
    https_only=False
)

# helper functions
def get_current_user_id(http_request: Request) -> int:
    user_id = http_request.session.get("user_id")

    if user_id is None:
        raise HTTPException(status_code=401, detail="Login required")

    return user_id

def visible_fridge_query(user: User):
    return (
        select(FridgeItem, User)
        .join(User, User.id == FridgeItem.user_id)
        .where(
            or_(
                FridgeItem.user_id == user.id,
                and_(
                    User.household_id == user.household_id,
                    FridgeItem.is_shared.is_(True)
                )
            )
        )
        .order_by(FridgeItem.id)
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


# FastAPI calls get_db() for that request, which opens a session connected to recipe.db and gives it to the route as db.
# When the request finishes, the session closes. Data saved with await db.commit() remains in recipe.db
# db is a database session, not the database itself. 
# db is used to read or save data. 
@app.post("/api/auth/login")
async def login(http_request: Request, request: LoginRequest, db: AsyncSession = Depends(get_db)): #AsyncSession tells FastAPI: "Before running this endpoint, call get_db() and give the database it provides to this parameter. Call that value db"
    existing_user = await find_user(db, request.email)

    if existing_user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    if not verify_password(request.password, existing_user.password_hash):
        raise HTTPException(status_code = 401, detail = "Invalid email or password")

    # when user logs in successfully, the ID and email is put into http_request.session
    # SessionMiddleware takes that session information and sends the browser a cookie named recipe_session
    # When the browser makes another request, it sends that cookie back. The middleware reads it and makes the info available at http_request.session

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
    user = await db.get(User, user_id)
    if user is None or user.household_id is None:
        raise HTTPException(status_code=401, detail="user has no household")

    try:
        result = await db.execute(visible_fridge_query(user))
        fridge_items = [item.name for item, creator in result.all()]

        initial_state = {
            "fridge_items": fridge_items,
            "user_prompt": request.prompt,
            "search_query": "",
            "raw_search_results": "",
            "final_recipes": []
        }

        # final_state is the complete state dictionary after all three graph steps finish. It is defined by AgentState in schemas.py:
        # {
        #   "fridge_items": [...],
        #   "user_prompt": "...",
        #   "search_query": "...",
        #   "raw_search_results": "...",
        #   "final_recipes": [...]
        # }

        # ainvoke returns the final merged state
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
    user = await db.get(User, user_id)

    if user is None or user.household_id is None:
        raise HTTPException(status_code=401, detail="user has no household")

    result = await db.execute(visible_fridge_query(user))

    return [
        {
            "id": item.id,
            "name": item.name,
            "quantity": item.quantity,
            "is_shared": item.is_shared,
            "added_by": creator.display_name or creator.email,
            "is_owner": item.user_id == user.id
        }
        for item, creator in result.all()
    ]
    
@app.post("/api/fridge", response_model=FridgeItemResponse, status_code=201)
async def add_fridge_item(
    request: FridgeItemCreate,
    http_request: Request,
    db: AsyncSession = Depends(get_db)
):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)

    if user is None:
        raise HTTPException(status_code=401, detail="Login required")

    if user.household_id is None:
        raise HTTPException(status_code=400, detail="User has no household")

    if request.cost_cents is not None:
        result = await db.execute(
            select(User.id).where(
                User.household_id == user.household_id,
                User.id.in_(request.participant_ids)
            )
        )

        valid_ids = set(result.scalars().all())
        if valid_ids != set(request.participant_ids):
            raise HTTPException(status_code=400, detail="every participant must belong to your household")


    item = FridgeItem(user_id=user_id, name=request.name.strip(), quantity=request.quantity, is_shared=request.is_shared)
    db.add(item)
    await db.flush()

    if request.cost_cents is not None:
        expense = Expense(
            household_id=user.household_id,
            paid_by_user_id=user.id,
            fridge_item_id=item.id,
            item_name=item.name,
            total_cents=request.cost_cents
        )
        db.add(expense)
        await db.flush()

        participant_ids = request.participant_ids

        base_share, extra_cents = divmod(request.cost_cents, len(participant_ids))

        extra_cent_ids = set(secrets.SystemRandom().sample(participant_ids, extra_cents))

        for participant_id in participant_ids:
            amount = base_share + (1 if participant_id in extra_cent_ids else 0)

            db.add(ExpenseShare(expense_id=expense.id, user_id=participant_id, amount_cents=amount))

        
    await db.commit()
    await db.refresh(item)
    return {
        "id": item.id,
        "name": item.name,
        "quantity": item.quantity,
        "is_shared": item.is_shared,
        "added_by": user.display_name or user.email,
        "is_owner": True,
    }

@app.patch("/api/fridge/{item_id}", response_model=FridgeItemResponse)
async def update_fridge_item(
    item_id: int,
    request: FridgeItemUpdate,
    http_request: Request,
    db: AsyncSession = Depends(get_db)
):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Login required")

    result = await db.execute(
        visible_fridge_query(user).where(FridgeItem.id == item_id)
    )
    visible_item = result.one_or_none()
    item, creator = visible_item

    if item is None:
        raise HTTPException(status_code=404, detail="Fridge item not found")

    updates = request.model_dump(exclude_unset=True)

    if "is_shared" in updates and item.user_id != user.id:
        raise HTTPException(status_code=403, detail="only the creator can change the sharing setting")
    

    if "name" in updates:
        name = updates["name"]
        if name is not None:
            name = name.strip()
            if not name:
                raise HTTPException(status_code=422, detail="Name cannot be empty")
            item.name = name

    if "quantity" in updates:
        item.quantity = updates["quantity"]

    if "is_shared" in updates:
        if updates["is_shared"] is None:
            raise HTTPException(
                status_code=422,
                detail="is_shared cannot be null"
            )
        item.is_shared = updates["is_shared"]

    await db.commit()
    await db.refresh(item)

    return {
        "id": item.id,
        "name": item.name,
        "quantity": item.quantity,
        "is_shared": item.is_shared,
        "added_by": user.display_name or user.email,
        "is_owner": True,
    }


@app.delete("/api/fridge/{item_id}")
async def delete_fridge_item(item_id: int, http_request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Login required")
    
    result = await db.execute(
        visible_fridge_query(user).where(FridgeItem.id == item_id)
    )
    visible_item = result.one_or_none()
    item, creator = visible_item

    if item is None:
        raise HTTPException(status_code=404, detail="Fridge item not found")

    await db.delete(item)
    await db.commit()
    return {"detail": "Fridge item deleted"}

@app.post("/api/auth/logout")
async def logout(http_request: Request):
    http_request.session.clear()
    return {"detail": "Logged out"}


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


# gets the logged-in user's id from their login session
# generates a random code
# saves the hash of the code in household_invites, along with the household and a seven-day expiry
# returns the original code once, so the user can copy and send it. the code itself is not stored in the database

@app.post("/api/households/invites")
async def create_household_invite(http_request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)

    if user is None or user.household_id is None:
        raise HTTPException(status_code=401, detail="User has no household")

    code = secrets.token_urlsafe(24)
    token_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()

    invite = HouseholdInvite(
        household_id=user.household_id,
        created_by_user_id=user.id,
        token_hash=token_hash,
        expires_at=datetime.utcnow() + timedelta(days=7)
    )

    db.add(invite)
    await db.commit()
    return {
        "code": code,
        "expires_at": invite.expires_at
    }

@app.post("/api/households/join")
async def join_household(request: HouseholdJoinRequest, http_request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)

    if user is None or user.household_id is None:
        raise HTTPException(status_code=401, detail="user has no household")

    token_hash = hashlib.sha256(request.code.strip().encode("utf-8")).hexdigest()

    result = await db.execute(select(HouseholdInvite).where(HouseholdInvite.token_hash == token_hash))
    invite = result.scalar_one_or_none()

    if invite is None:
        raise HTTPException(status_code=404, detail="invite code is invalid")

    if invite.household_id == user.household_id:
        raise HTTPException(status_code=409, detail="you are already in this household")

    now = datetime.utcnow()

    # claim the invite only if it has not expired or already been used
    result = await db.execute(
        update(HouseholdInvite).where(HouseholdInvite.id == invite.id, HouseholdInvite.accepted_at.is_(None), HouseholdInvite.expires_at > now).values(accepted_at=now).returning(HouseholdInvite.household_id)
    )
    new_household_id = result.scalar_one_or_none()

    if new_household_id is None:
        raise HTTPException(status_code=400, detail="invite code has expired or has already been used")

    user.household_id = new_household_id

    # keep the joining user's existing items private
    await db.execute(update(FridgeItem).where(FridgeItem.user_id == user.id).values(is_shared=False))

    await db.commit()
    return {"detail": "joined household"}


@app.get("/api/households/members")
async def get_household_members(http_request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)

    if user is None or user.household_id is None:
        raise HTTPException(status_code=401, detail="user has no household")

    result = await db.execute(select(User).where(User.household_id == user.household_id).order_by(User.id))
    members = result.scalars().all()

    return [
        {
            "id": member.id,
            "name": member.display_name or member.email
        }
        for member in members
    ]

@app.get("/api/expenses")
async def get_expenses(http_request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)

    if user is None or user.household_id is None:
        raise HTTPException(status_code=401, detail="user has no household")

    expense_result = await db.execute(
        select(Expense, User)
        .join(User, Expense.paid_by_user_id == User.id)
        .where(
            Expense.household_id == user.household_id,
            Expense.cancelled_at.is_(None)
        )
        .order_by(Expense.id.desc())
    )

    expenses = {}
    for expense, payer in expense_result.all():
        expenses[expense.id] = {
            "id": expense.id,
            "item_name": expense.item_name,
            "total_cents": expense.total_cents,
            "paid_by": payer.display_name or payer.email,
            "paid_by_user_id": payer.id,
            "shares": []
        }

    share_result = await db.execute(
        select(ExpenseShare, User, Repayment)
        .join(User, ExpenseShare.user_id == User.id)
        .join(Expense, ExpenseShare.expense_id == Expense.id)
        .outerjoin(Repayment, Repayment.expense_share_id == ExpenseShare.id)
        .where(
            Expense.household_id == user.household_id,
            Expense.cancelled_at.is_(None)
        )
    )

    for share, participant, repayment in share_result.all():
        expenses[share.expense_id]["shares"].append({
            "id": share.id,
            "name": participant.display_name or participant.email,
            "user_id": participant.id,
            "amount_cents": share.amount_cents,
            "repayment_id": repayment.id if repayment else None,
            "confirmed_at": repayment.confirmed_at if repayment else None
        })

    return list(expenses.values())


@app.post("/api/shares/{share_id}/repayment", status_code=201)
async def request_repayment_confirmation(
    share_id: int,
    http_request: Request,
    db: AsyncSession = Depends(get_db)
):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)

    if user is None or user.household_id is None:
        raise HTTPException(status_code=401, detail="User has no household")

    result = await db.execute(
        select(ExpenseShare, Expense)
        .join(Expense, ExpenseShare.expense_id == Expense.id)
        .where(
            ExpenseShare.id == share_id,
            Expense.household_id == user.household_id,
            Expense.cancelled_at.is_(None)
        )
    )
    row = result.one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="Share not found")

    share, expense = row

    if share.user_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="You can only request confirmation for your own share"
        )

    if share.user_id == expense.paid_by_user_id or share.amount_cents == 0:
        raise HTTPException(status_code=400, detail="This share cannot be repaid")

    repayment = Repayment(expense_share_id=share.id)
    db.add(repayment)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        existing = await db.execute(
            select(Repayment.id).where(Repayment.expense_share_id == share.id)
        )
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=409,
                detail="A repayment request already exists"
            ) from exc
        raise

    await db.refresh(repayment)
    return {
        "id": repayment.id,
        "detail": "Awaiting confirmation"
    }

@app.post("/api/repayments/{repayment_id}/confirm")
async def confirm_repayment(repayment_id: int, http_request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_current_user_id(http_request)
    user = await db.get(User, user_id)

    if user is None or user.household_id is None:
        raise HTTPException(status_code=401, detail="user has no household")

    result = await db.execute(
        select(Repayment, Expense)
        .join(ExpenseShare, Repayment.expense_share_id == ExpenseShare.id)
        .join(Expense, ExpenseShare.expense_id == Expense.id)
        .where(
            Repayment.id == repayment_id,
            Expense.household_id == user.household_id,
            Expense.cancelled_at.is_(None)
        )
    )
    row = result.one_or_none()

    if row is None:
        raise HTTPException(status_code=404, detail="repayment request not found")

    repayment, expense = row

    if expense.paid_by_user_id != user.id:
        raise HTTPException(status_code=403, detail="only the original payer can confirm repayment")

    result = await db.execute(
        update(Repayment)
        .where(
            Repayment.id == repayment.id,
            Repayment.confirmed_at.is_(None)
        )
        .values(confirmed_at=datetime.utcnow())
        .returning(Repayment.id)

    )

    if result.scalar_one_or_none() is None:
        await db.rollback()
        raise HTTPException(status_code=409, detail="repayment already confirmed")

    await db.commit()
    return {"detail": "repayment confirmed"}

    

    