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


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=512)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class MeResponse(BaseModel):
    user_id: str
    tenant_id: str
    email: str
    role: str
