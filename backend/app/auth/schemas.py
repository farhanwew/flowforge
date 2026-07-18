from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    # tenant_slug required alongside email: users.email is unique per-tenant,
    # not globally, so email alone can't identify a single user. See
    # Prompts/03-api-auth.md.
    #
    # Plain str, not EmailStr: EmailStr's underlying email-validator rejects
    # RFC 2606 reserved TLDs (.test, .example, .invalid) by default, and
    # *.test addresses are the seed/test-fixture convention used throughout
    # this codebase (see app/seed.py, tests/conftest.py). Format validation
    # here buys little anyway — a malformed value simply won't match any row.
    tenant_slug: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    """Internal shape only -- _issue_tokens still mints/returns the full
    pair, but no route handler exposes refresh_token in a JSON body
    anymore (it travels via Set-Cookie only). See AccessTokenOut."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class AccessTokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeResponse(BaseModel):
    user_id: str
    tenant_id: str
    email: str
    role: str


class RegisterRequest(BaseModel):
    tenant_name: str = Field(min_length=1, max_length=100)
    tenant_slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9-]+$")
    admin_email: str = Field(min_length=1, max_length=320)
    admin_password: str = Field(min_length=4, max_length=200)
