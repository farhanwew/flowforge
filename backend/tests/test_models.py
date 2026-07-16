"""Model-level constraint tests — the unique constraints the schema promises."""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Role,
    Run,
    RunStatus,
    RunStep,
    StepStatus,
    StepType,
    TriggerType,
    User,
    Workflow,
    WorkflowVersion,
)
from app.models.tenant import Tenant


async def test_unique_tenant_email(admin_session: AsyncSession):
    tenant = Tenant(name="Uniq Co", slug=f"uniq-{uuid.uuid4().hex[:12]}")
    admin_session.add(tenant)
    await admin_session.flush()

    admin_session.add(
        User(tenant_id=tenant.id, email="dup@x.test", password_hash="x", role=Role.ADMIN)
    )
    await admin_session.flush()

    admin_session.add(
        User(tenant_id=tenant.id, email="dup@x.test", password_hash="x", role=Role.EDITOR)
    )
    with pytest.raises(IntegrityError):
        await admin_session.flush()
    await admin_session.rollback()


async def test_unique_workflow_version_number(admin_session: AsyncSession):
    tenant = Tenant(name="Ver Co", slug=f"ver-{uuid.uuid4().hex[:12]}")
    admin_session.add(tenant)
    await admin_session.flush()
    user = User(tenant_id=tenant.id, email="v@x.test", password_hash="x", role=Role.ADMIN)
    admin_session.add(user)
    await admin_session.flush()
    workflow = Workflow(tenant_id=tenant.id, name="WF", created_by=user.id)
    admin_session.add(workflow)
    await admin_session.flush()

    admin_session.add(
        WorkflowVersion(
            tenant_id=tenant.id,
            workflow_id=workflow.id,
            version_number=1,
            dag_definition={},
            created_by=user.id,
        )
    )
    await admin_session.flush()
    admin_session.add(
        WorkflowVersion(
            tenant_id=tenant.id,
            workflow_id=workflow.id,
            version_number=1,
            dag_definition={},
            created_by=user.id,
        )
    )
    with pytest.raises(IntegrityError):
        await admin_session.flush()
    await admin_session.rollback()


async def test_unique_run_step_key(admin_session: AsyncSession):
    tenant = Tenant(name="Step Co", slug=f"step-{uuid.uuid4().hex[:12]}")
    admin_session.add(tenant)
    await admin_session.flush()
    user = User(tenant_id=tenant.id, email="s@x.test", password_hash="x", role=Role.ADMIN)
    admin_session.add(user)
    await admin_session.flush()
    workflow = Workflow(tenant_id=tenant.id, name="WF", created_by=user.id)
    admin_session.add(workflow)
    await admin_session.flush()
    version = WorkflowVersion(
        tenant_id=tenant.id,
        workflow_id=workflow.id,
        version_number=1,
        dag_definition={},
        created_by=user.id,
    )
    admin_session.add(version)
    await admin_session.flush()
    run = Run(
        tenant_id=tenant.id,
        workflow_id=workflow.id,
        workflow_version_id=version.id,
        status=RunStatus.PENDING,
        trigger_type=TriggerType.MANUAL,
    )
    admin_session.add(run)
    await admin_session.flush()

    admin_session.add(
        RunStep(
            tenant_id=tenant.id,
            run_id=run.id,
            step_key="fetch",
            type=StepType.HTTP,
            status=StepStatus.PENDING,
        )
    )
    await admin_session.flush()
    admin_session.add(
        RunStep(
            tenant_id=tenant.id,
            run_id=run.id,
            step_key="fetch",  # duplicate within the same run
            type=StepType.HTTP,
            status=StepStatus.PENDING,
        )
    )
    with pytest.raises(IntegrityError):
        await admin_session.flush()
    await admin_session.rollback()
