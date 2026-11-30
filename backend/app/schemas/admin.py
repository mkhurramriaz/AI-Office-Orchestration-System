from pydantic import BaseModel

from app.schemas.user import UserResponse


class ManagerOverviewItem(UserResponse):
    team_size: int
    projects_managed: int
    total_tasks: int
    pending_tasks: int
    in_progress_tasks: int
    completed_tasks: int


class EmployeeOverviewItem(UserResponse):
    total_assigned_tasks: int
    pending_tasks: int
    in_progress_tasks: int
    completed_tasks: int


class AdminOverviewResponse(BaseModel):
    total_users: int
    active_users: int
    inactive_users: int
    users_by_account_role: dict[str, int]
    employees_by_department: dict[str, int]
    employees_by_professional_role: dict[str, int]
    total_projects: int
    projects_by_status: dict[str, int]
    total_tasks: int
    tasks_by_status: dict[str, int]
    managers: list[ManagerOverviewItem]
    employees: list[EmployeeOverviewItem]
