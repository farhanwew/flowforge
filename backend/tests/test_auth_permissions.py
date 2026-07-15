from app.auth.permissions import Permission, role_has_permission
from app.models import Role


def test_viewer_is_read_only() -> None:
    assert role_has_permission(Role.VIEWER, Permission.WORKFLOW_READ)
    assert not role_has_permission(Role.VIEWER, Permission.WORKFLOW_WRITE)
    assert not role_has_permission(Role.VIEWER, Permission.WORKFLOW_DELETE)
    assert not role_has_permission(Role.VIEWER, Permission.RUN_TRIGGER)
    assert not role_has_permission(Role.VIEWER, Permission.USER_MANAGE)


def test_editor_can_read_write_and_trigger_but_not_delete_or_manage_users() -> None:
    assert role_has_permission(Role.EDITOR, Permission.WORKFLOW_READ)
    assert role_has_permission(Role.EDITOR, Permission.WORKFLOW_WRITE)
    assert role_has_permission(Role.EDITOR, Permission.RUN_TRIGGER)
    assert not role_has_permission(Role.EDITOR, Permission.WORKFLOW_DELETE)
    assert not role_has_permission(Role.EDITOR, Permission.USER_MANAGE)


def test_admin_has_every_permission() -> None:
    for permission in Permission:
        assert role_has_permission(Role.ADMIN, permission)
