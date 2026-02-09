from fastapi import APIRouter, HTTPException, Depends
from app.core.db import db
from app.schemas.user_schema import (
    UserResponse,
    CreateUserRequest,
    UpdateUserStatusRequest,
    UpdateUserRoleRequest,
    BulkCreateUserRequest
)
from app.middleware.auth import require_role
from app.services.clerk_service import create_clerk_user
from app.services.token_service import create_password_setup_token
from app.services.email_service import send_password_setup_email

router = APIRouter(prefix="/users", tags=["Users"])


# =========================================================
# LIST USERS
# - SUPER_ADMIN: all users or by tenant_id
# - TENANT_ADMIN: only own tenant users
# =========================================================
@router.get("/", response_model=list[UserResponse])
async def list_users(
    tenant_id: str | None = None,
    current_user=Depends(require_role("SUPER_ADMIN", "TENANT_ADMIN"))
):
    if current_user.role == "TENANT_ADMIN":
        if tenant_id and tenant_id != str(current_user.tenant_id):
            raise HTTPException(
                status_code=403,
                detail="Access denied to this tenant's users"
            )
        return await db.userprofile.find_many(
            where={"tenant_id": str(current_user.tenant_id)}
        )

    # SUPER_ADMIN
    if tenant_id:
        return await db.userprofile.find_many(
            where={"tenant_id": tenant_id}
        )

    return await db.userprofile.find_many()


# =========================================================
# GET SINGLE USER DETAILS
# - SUPER_ADMIN: any user
# - TENANT_ADMIN: only same tenant
# =========================================================
@router.get("/{user_id}", response_model=UserResponse)
async def get_user_details(
    user_id: str,
    current_user=Depends(require_role("SUPER_ADMIN", "TENANT_ADMIN"))
):
    user = await db.userprofile.find_unique(
        where={"user_id": user_id}
    )

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if (
        current_user.role == "TENANT_ADMIN"
        and str(user.tenant_id) != str(current_user.tenant_id)
    ):
        raise HTTPException(
            status_code=403,
            detail="Not authorized to view this user"
        )

    return user


# =========================================================
# CREATE SINGLE USER
# =========================================================
@router.post("/", response_model=UserResponse)
async def create_user(
    payload: CreateUserRequest,
    current_user=Depends(require_role("SUPER_ADMIN", "TENANT_ADMIN"))
):
    if (
        current_user.role == "TENANT_ADMIN"
        and str(payload.tenant_id) != str(current_user.tenant_id)
    ):
        raise HTTPException(
            status_code=403,
            detail="Cannot create users for another tenant"
        )

    existing = await db.userprofile.find_unique(
        where={"email": payload.email}
    )
    if existing:
        raise HTTPException(
            status_code=400,
            detail="User with this email already exists"
        )

    try:
        clerk_user_id = await create_clerk_user(
            payload.email,
            payload.full_name
        )

        async with db.tx() as tx:
            user = await tx.userprofile.create(
                data={
                    "tenant_id": str(payload.tenant_id),
                    "clerk_user_id": clerk_user_id,
                    "full_name": payload.full_name,
                    "email": payload.email,
                    "role": payload.role,
                    "status": "pending"
                }
            )

            token = await create_password_setup_token(
                user.user_id,
                db_client=tx
            )

            await send_password_setup_email(
                payload.email,
                payload.full_name,
                token
            )

            return user

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create user: {str(e)}"
        )


# =========================================================
# UPDATE USER STATUS
# =========================================================
@router.patch("/{user_id}/status")
async def update_user_status(
    user_id: str,
    payload: UpdateUserStatusRequest,
    current_user=Depends(require_role("SUPER_ADMIN", "TENANT_ADMIN"))
):
    target_user = await db.userprofile.find_unique(
        where={"user_id": user_id}
    )
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    if (
        current_user.role == "TENANT_ADMIN"
        and str(target_user.tenant_id) != str(current_user.tenant_id)
    ):
        raise HTTPException(
            status_code=403,
            detail="Not authorized to update this user"
        )

    return await db.userprofile.update(
        where={"user_id": user_id},
        data={"status": payload.status}
    )


# =========================================================
# UPDATE USER ROLE
# =========================================================
@router.patch("/{user_id}/role")
async def update_user_role(
    user_id: str,
    payload: UpdateUserRoleRequest,
    current_user=Depends(require_role("SUPER_ADMIN", "TENANT_ADMIN"))
):
    target_user = await db.userprofile.find_unique(
        where={"user_id": user_id}
    )
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    if (
        current_user.role == "TENANT_ADMIN"
        and str(target_user.tenant_id) != str(current_user.tenant_id)
    ):
        raise HTTPException(
            status_code=403,
            detail="Not authorized to update this user"
        )

    return await db.userprofile.update(
        where={"user_id": user_id},
        data={"role": payload.role}
    )


# =========================================================
# BULK CREATE USERS
# =========================================================
@router.post("/bulk", response_model=dict)
async def bulk_create_users(
    payload: BulkCreateUserRequest,
    current_user=Depends(require_role("SUPER_ADMIN", "TENANT_ADMIN"))
):
    created_users: list[str] = []
    skipped_users: list[dict] = []

    for user in payload.users:
        if (
            current_user.role == "TENANT_ADMIN"
            and str(user.tenant_id) != str(current_user.tenant_id)
        ):
            skipped_users.append({
                "email": user.email,
                "reason": "Tenant admin cannot add users to another tenant"
            })
            continue

        existing = await db.userprofile.find_unique(
            where={"email": user.email}
        )
        if existing:
            skipped_users.append({
                "email": user.email,
                "reason": "User already exists"
            })
            continue

        try:
            clerk_user_id = await create_clerk_user(
                user.email,
                user.full_name
            )

            async with db.tx() as tx:
                db_user = await tx.userprofile.create(
                    data={
                        "tenant_id": str(user.tenant_id),
                        "clerk_user_id": clerk_user_id,
                        "full_name": user.full_name,
                        "email": user.email,
                        "role": user.role,
                        "status": "pending"
                    }
                )

                token = await create_password_setup_token(
                    db_user.user_id,
                    db_client=tx
                )

                await send_password_setup_email(
                    user.email,
                    user.full_name,
                    token
                )

                created_users.append(db_user.user_id)

        except Exception as e:
            skipped_users.append({
                "email": user.email,
                "reason": str(e)
            })

    return {
        "created_count": len(created_users),
        "created_user_ids": created_users,
        "skipped": skipped_users
    }


# =========================================================
# DELETE USER
# - SUPER_ADMIN: can delete any user
# - TENANT_ADMIN: can delete users in their tenant
# =========================================================
@router.delete("/{user_id}")
async def delete_user(
    user_id: str,
    current_user=Depends(require_role("SUPER_ADMIN", "TENANT_ADMIN"))
):
    target_user = await db.userprofile.find_unique(
        where={"user_id": user_id}
    )
    
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Check authorization
    if (
        current_user.role == "TENANT_ADMIN"
        and str(target_user.tenant_id) != str(current_user.tenant_id)
    ):
        raise HTTPException(
            status_code=403,
            detail="Not authorized to delete this user"
        )
    
    # Don't allow deleting yourself
    if str(target_user.user_id) == str(current_user.user_id):
        raise HTTPException(
            status_code=400,
            detail="Cannot delete your own user account"
        )
    
    try:
        deleted_user = await db.userprofile.delete(
            where={"user_id": user_id}
        )
        return {
            "message": "User deleted successfully",
            "user_id": str(deleted_user.user_id),
            "email": deleted_user.email
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to delete user: {str(e)}"
        )
