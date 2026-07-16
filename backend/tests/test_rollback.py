"""Copy-forward rollback semantics: versions are immutable and version_number
is strictly monotonic. A "rollback" is a NEW version copying an older one's
definition, never a mutation of the old row. See ADR 0001 / Prompts/01.

These tests exercise the DB-level invariants the schema enforces (the unique
constraint, the self-referencing source_version_id). The rollback *operation*
itself — the API endpoint that copies a definition forward — is built in
feat/workflow-crud; here we prove the data model supports it correctly and
that immutability isn't accidentally violable at the constraint level.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Role, User, Workflow, WorkflowVersion
from app.models.tenant import Tenant


async def _make_workflow_with_v1(session: AsyncSession) -> tuple[Workflow, WorkflowVersion]:
    # uuid4, not id(session): CPython recycles object ids after garbage
    # collection, so two different test invocations can end up with the
    # same id(session) and collide on the tenant slug's unique constraint.
    tenant = Tenant(name="Rollback Test Co", slug=f"rb-{uuid.uuid4().hex[:12]}")
    session.add(tenant)
    await session.flush()

    user = User(
        tenant_id=tenant.id, email="owner@rb.test", password_hash="x", role=Role.ADMIN
    )
    session.add(user)
    await session.flush()

    workflow = Workflow(tenant_id=tenant.id, name="Rollback WF", created_by=user.id)
    session.add(workflow)
    await session.flush()

    v1 = WorkflowVersion(
        tenant_id=tenant.id,
        workflow_id=workflow.id,
        version_number=1,
        dag_definition={"steps": []},
        created_by=user.id,
    )
    session.add(v1)
    await session.flush()
    workflow.current_version_id = v1.id
    await session.commit()
    return workflow, v1


async def test_rollback_creates_new_monotonic_version(admin_session: AsyncSession):
    workflow, v1 = await _make_workflow_with_v1(admin_session)

    # Simulate what the rollback endpoint (feat/workflow-crud) will do:
    # copy v1's definition into a new version rather than touching v1.
    v2 = WorkflowVersion(
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
        version_number=2,
        dag_definition=dict(v1.dag_definition),
        created_by=v1.created_by,
        source_version_id=v1.id,
    )
    admin_session.add(v2)
    await admin_session.flush()
    workflow.current_version_id = v2.id
    await admin_session.commit()

    assert v2.version_number == 2
    assert v2.source_version_id == v1.id
    assert v2.dag_definition == v1.dag_definition
    assert workflow.current_version_id == v2.id
    # v1 itself is untouched — "rollback" never mutated the row it rolled back to.
    assert v1.version_number == 1
    assert v1.source_version_id is None


async def test_duplicate_version_number_rejected(admin_session: AsyncSession):
    workflow, v1 = await _make_workflow_with_v1(admin_session)

    duplicate = WorkflowVersion(
        tenant_id=workflow.tenant_id,
        workflow_id=workflow.id,
        version_number=1,  # already taken by v1
        dag_definition={"steps": []},
        created_by=v1.created_by,
    )
    admin_session.add(duplicate)
    with pytest.raises(IntegrityError):
        await admin_session.flush()
    await admin_session.rollback()
