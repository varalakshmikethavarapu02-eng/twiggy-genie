import asyncio
from contextlib import asynccontextmanager
import secrets
import uuid

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    create_access_token,
    get_current_user,
    get_password_hash,
    verify_password,
)
from app.config import settings
from app.database import Base, engine, get_db
from app.genie import router as genie_router
from app.models import User
from app.migrations import initialize_database
from app.mcp_server import mcp_http_app, reset_mcp_session_manager
from app.routers.commerce import router as commerce_router
from app.schemas import (
    EvalTokenRequest,
    EvalTokenResponse,
    TokenResponse,
    UserCreate,
    UserLogin,
    UserResponse,
    UserUpdate,
)
from app.simulator import simulator_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle manager for startup and shutdown events."""
    initialize_database(engine)
    # The MCP SDK session manager is single-use. FastAPI apps can enter their
    # lifespan more than once (for example across TestClient instances), so
    # create a fresh manager and bind it to the mounted transport each time.
    session_manager = reset_mcp_session_manager()
    async with session_manager.run():
        stop_event = asyncio.Event()
        sim_task = None
        if settings.simulator_enabled:
            sim_task = asyncio.create_task(simulator_loop(stop_event))
        try:
            yield
        finally:
            if sim_task is not None:
                stop_event.set()
                sim_task.cancel()
                try:
                    await sim_task
                except asyncio.CancelledError:
                    pass


app = FastAPI(
    title="Twiggy Genie API",
    description=(
        "Food-ordering platform for India AI Open 2026 hackathon"
    ),
    version="0.2.0",
    lifespan=lifespan,
)
app.include_router(commerce_router)
app.include_router(genie_router)


@app.get("/health", tags=["Health"])
def health_check():
    """Health check endpoint to verify service status."""
    return {"status": "healthy", "service": "twiggy-genie-backend"}


@app.post(
    "/api/auth/signup",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Auth"],
)
def signup(user_in: UserCreate, db: Session = Depends(get_db)):
    """Register a new user with profile details and hashed password."""
    normalized_email = user_in.email.strip().lower()
    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    hashed_pwd = get_password_hash(user_in.password)
    user = User(
        name=user_in.name,
        email=normalized_email,
        hashed_password=hashed_pwd,
        address=user_in.address,
        city=user_in.city,
        latitude=user_in.latitude,
        longitude=user_in.longitude,
        diet=user_in.diet.value if hasattr(user_in.diet, "value") else user_in.diet,
        allergens=user_in.allergens,
        food_dislikes=user_in.food_dislikes,
        default_budget=user_in.default_budget,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )
    db.refresh(user)
    return user


@app.post("/api/auth/login", response_model=TokenResponse, tags=["Auth"])
def login(login_in: UserLogin, db: Session = Depends(get_db)):
    """Authenticate user credentials and return a JWT access token."""
    normalized_email = login_in.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(login_in.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(data={"sub": str(user.id)})
    return {
        "access_token": access_token,
        "token_type": "bearer",
    }


@app.post(
    "/api/eval/token",
    response_model=EvalTokenResponse,
    tags=["Eval"],
)
def create_eval_token(eval_in: EvalTokenRequest, db: Session = Depends(get_db)):
    """Create a fresh evaluation user and return a bearer JWT token."""
    unique_id = uuid.uuid4().hex
    internal_email = f"eval-{unique_id}@eval.example.com"
    random_password = secrets.token_urlsafe(32)
    user = User(
        name=f"Eval User {unique_id[:8]}",
        email=internal_email,
        hashed_password=get_password_hash(random_password),
        city=eval_in.city,
        diet=eval_in.diet.value if hasattr(eval_in.diet, "value") else eval_in.diet,
        allergens=eval_in.allergens,
        default_budget=eval_in.budget,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(data={"sub": str(user.id)})
    return {"token": token}


@app.get("/api/profile", response_model=UserResponse, tags=["Profile"])
def get_profile(current_user: User = Depends(get_current_user)):
    """Return the authenticated user's profile."""
    return current_user


@app.patch("/api/profile", response_model=UserResponse, tags=["Profile"])
def update_profile(
    profile_in: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update only the supplied profile fields for the authenticated user."""
    updates = profile_in.model_dump(exclude_unset=True)
    non_nullable_fields = {"name", "diet", "allergens", "onboarding_completed"}
    for field, value in updates.items():
        if field in non_nullable_fields and value is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Field '{field}' cannot be null",
            )
        if field == "diet" and hasattr(value, "value"):
            value = value.value
        setattr(current_user, field, value)

    db.commit()
    db.refresh(current_user)
    return current_user


# Keep this fallback mount last so existing REST routes retain precedence.
# The SDK app serves its own `/mcp` route, while the outer middleware authenticates
# every Streamable HTTP exchange before the SDK handles it.
app.mount("/", mcp_http_app)
