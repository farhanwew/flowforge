import enum

from app.models import Role


class Permission(enum.StrEnum):
    WORKFLOW_READ = "workflow:read"
    WORKFLOW_WRITE = "workflow:write"
    RUN_TRIGGER = "run:trigger"
    USER_MANAGE = "user:manage"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.VIEWER: frozenset({Permission.WORKFLOW_READ}),
    Role.EDITOR: frozenset(
        {Permission.WORKFLOW_READ, Permission.WORKFLOW_WRITE, Permission.RUN_TRIGGER}
    ),
    Role.ADMIN: frozenset(
        {
            Permission.WORKFLOW_READ,
            Permission.WORKFLOW_WRITE,
            Permission.RUN_TRIGGER,
            Permission.USER_MANAGE,
        }
    ),
}


def role_has_permission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
