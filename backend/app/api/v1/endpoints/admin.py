from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_roles
from app.models.enums import Department, ProfessionalRole, ProjectStatus, TaskStatus, UserRole
from app.models.project import Project
from app.models.task import Task
from app.models.user import User
from app.schemas.admin import AdminOverviewResponse, EmployeeOverviewItem, ManagerOverviewItem
from app.schemas.user import UserResponse

router = APIRouter()


async def _group_counts(session: AsyncSession, model, column, *conditions) -> dict[str, int]:
    result = await session.execute(select(column, func.count(model.id)).where(*conditions).group_by(column))
    return {str(key.value if hasattr(key, "value") else key): count for key, count in result.all() if key is not None}


@router.get("/overview", response_model=AdminOverviewResponse)
async def get_admin_overview(
    session: Annotated[AsyncSession, Depends(get_db)],
    _admin: Annotated[User, Depends(require_roles([UserRole.ADMIN]))],
) -> AdminOverviewResponse:
    grouped_user_counts = await _group_counts(session, User, User.role)
    user_counts = {role.value: grouped_user_counts.get(role.value, 0) for role in UserRole}
    grouped_departments = await _group_counts(session, User, User.department, User.role == UserRole.EMPLOYEE)
    department_counts = {department.value: grouped_departments.get(department.value, 0) for department in Department}
    grouped_professional_roles = await _group_counts(session, User, User.professional_role, User.role == UserRole.EMPLOYEE)
    professional_counts = {role.value: grouped_professional_roles.get(role.value, 0) for role in ProfessionalRole}
    project_counts = await _group_counts(session, Project, Project.status)
    task_counts = await _group_counts(session, Task, Task.status)

    manager_result = await session.execute(
        select(User).where(User.role == UserRole.MANAGER).order_by(User.full_name)
    )
    managers = manager_result.scalars().all()
    manager_stats: dict[object, tuple[int, int, int, int, int, int]] = {}
    if managers:
        manager_ids = [manager.id for manager in managers]
        manager_result = await session.execute(
            select(
                Project.created_by,
                func.count(func.distinct(Project.id)),
                func.count(func.distinct(case((User.role == UserRole.EMPLOYEE, Task.assigned_to)))),
                func.count(Task.id),
                func.sum(case((Task.status == TaskStatus.TODO, 1), else_=0)),
                func.sum(case((Task.status == TaskStatus.IN_PROGRESS, 1), else_=0)),
                func.sum(case((Task.status == TaskStatus.COMPLETED, 1), else_=0)),
            )
            .outerjoin(Task, Task.project_id == Project.id)
            .outerjoin(User, Task.assigned_to == User.id)
            .where(Project.created_by.in_(manager_ids))
            .group_by(Project.created_by)
        )
        manager_stats = {
            row[0]: tuple(int(value or 0) for value in row[1:])
            for row in manager_result.all()
        }

    employee_result = await session.execute(
        select(User).where(User.role == UserRole.EMPLOYEE).order_by(User.full_name)
    )
    employees = employee_result.scalars().all()
    employee_stats: dict[object, tuple[int, int, int, int]] = {}
    if employees:
        employee_result = await session.execute(
            select(
                Task.assigned_to,
                func.count(Task.id),
                func.sum(case((Task.status == TaskStatus.TODO, 1), else_=0)),
                func.sum(case((Task.status == TaskStatus.IN_PROGRESS, 1), else_=0)),
                func.sum(case((Task.status == TaskStatus.COMPLETED, 1), else_=0)),
            )
            .where(Task.assigned_to.in_([employee.id for employee in employees]))
            .group_by(Task.assigned_to)
        )
        employee_stats = {
            row[0]: tuple(int(value or 0) for value in row[1:])
            for row in employee_result.all()
        }
    totals = await session.execute(
        select(
            func.count(User.id),
            func.sum(case((User.is_active.is_(True), 1), else_=0)),
        )
    )
    total_users, active_users = totals.one()
    return AdminOverviewResponse(
        total_users=total_users or 0,
        active_users=active_users or 0,
        inactive_users=(total_users or 0) - (active_users or 0),
        users_by_account_role=user_counts,
        employees_by_department=department_counts,
        employees_by_professional_role=professional_counts,
        total_projects=sum(project_counts.values()),
        projects_by_status=project_counts,
        total_tasks=sum(task_counts.values()),
        tasks_by_status=task_counts,
        managers=[
            ManagerOverviewItem(
                **UserResponse.model_validate(manager).model_dump(),
                team_size=(stats := manager_stats.get(manager.id, (0, 0, 0, 0, 0, 0)))[1],
                projects_managed=stats[0],
                total_tasks=stats[2],
                pending_tasks=stats[3],
                in_progress_tasks=stats[4],
                completed_tasks=stats[5],
            )
            for manager in managers
        ],
        employees=[
            EmployeeOverviewItem(
                **UserResponse.model_validate(employee).model_dump(),
                total_assigned_tasks=(stats := employee_stats.get(employee.id, (0, 0, 0, 0)))[0],
                pending_tasks=stats[1],
                in_progress_tasks=stats[2],
                completed_tasks=stats[3],
            )
            for employee in employees
        ],
    )
