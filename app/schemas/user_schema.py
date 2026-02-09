
from uuid import UUID
from datetime import datetime
from typing import List
from pydantic import BaseModel, EmailStr
from typing import Optional

class UserResponse(BaseModel):
    user_id: UUID
    tenant_id: Optional[UUID]
    full_name: str
    email: str
    role: str
    status: str
    created_at: datetime

    class Config:
        from_attributes = True

class CreateUserRequest(BaseModel):
    tenant_id: UUID
    full_name: str
    email: str
    role: str

class UpdateUserStatusRequest(BaseModel):
    status: str

class UpdateUserRoleRequest(BaseModel):
    role: str

class MeResponse(BaseModel):
    user_id: UUID
    email: str
    role: str
    tenant_id: Optional[UUID]
    tenant_name: Optional[str]


class BulkCreateUserItem(BaseModel):
    tenant_id: UUID
    full_name: str
    email: EmailStr
    role: str

class BulkCreateUserRequest(BaseModel):
    users: List[BulkCreateUserItem]

class BulkCreateUserResponse(BaseModel):
    created_count: int
    skipped: list[dict]
