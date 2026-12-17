"""Task CRUD with role-based permissions.

  user    : create; see/edit tasks they own or are assigned; delete only their own;
            cannot assign tasks to anyone.
  manager : see/edit ALL tasks; assign tasks (to users only); delete only their own.
  admin   : everything, including deleting any task.
"""
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import ColumnElement, or_, select

from app.api.deps import CurrentUser, DbSession
from app.models.task import Task, TaskPriority, TaskStatus
from app.models.user import Role, User
from app.schemas.task import TaskCreate, TaskOut, TaskUpdate

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _can_assign(user: User) -> bool:
    return user.role in (Role.MANAGER, Role.ADMIN)


def _visibility(user: User) -> ColumnElement[bool]:
    """SQL condition for 'tasks this user is allowed to see'."""
    if _can_assign(user):  # managers and admins see everything
        return Task.id.is_not(None)  # always true
    return or_(Task.owner_id == user.id, Task.assignee_id == user.id)


def _get_visible_task(db: DbSession, user: User, task_id: int) -> Task:
    """Fetch a task the user may see, else 404.

    404 (not 403) for other people's tasks, so ids can't be probed to learn
    which tasks exist.
    """
    task = db.scalar(select(Task).where(Task.id == task_id, _visibility(user)))
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")
    return task


def _check_assignee(db: DbSession, user: User, assignee_id: int | None) -> None:
    if assignee_id is None:
        return
    if not _can_assign(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only managers and admins can assign tasks")
    assignee = db.get(User, assignee_id)
    # Tasks are assigned to people doing the work: active accounts with role 'user'.
    # Same message for every failure, so this can't be used to probe other accounts' roles.
    if assignee is None or not assignee.is_active or assignee.role != Role.USER:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Assignee must be an existing, active user"
        )


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(body: TaskCreate, user: CurrentUser, db: DbSession) -> Task:
    _check_assignee(db, user, body.assignee_id)
    task = Task(**body.model_dump(), owner_id=user.id)
    db.add(task)
    db.commit()
    return task


@router.get("", response_model=list[TaskOut])
def list_tasks(
    user: CurrentUser,
    db: DbSession,
    status_filter: Annotated[TaskStatus | None, Query(alias="status")] = None,
    priority: TaskPriority | None = None,
    assignee_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Task]:
    stmt = select(Task).where(_visibility(user))
    if status_filter is not None:
        stmt = stmt.where(Task.status == status_filter)
    if priority is not None:
        stmt = stmt.where(Task.priority == priority)
    if assignee_id is not None:
        stmt = stmt.where(Task.assignee_id == assignee_id)
    # id as tiebreaker keeps pages stable when several tasks share a timestamp.
    stmt = stmt.order_by(Task.created_at.desc(), Task.id.desc()).limit(limit).offset(offset)
    return list(db.scalars(stmt))


@router.get("/{task_id}", response_model=TaskOut)
def read_task(task_id: int, user: CurrentUser, db: DbSession) -> Task:
    return _get_visible_task(db, user, task_id)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(task_id: int, body: TaskUpdate, user: CurrentUser, db: DbSession) -> Task:
    task = _get_visible_task(db, user, task_id)
    changes = body.model_dump(exclude_unset=True)
    if "assignee_id" in changes:
        _check_assignee(db, user, changes["assignee_id"])
        if changes["assignee_id"] is None and not _can_assign(user):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only managers and admins can assign tasks")
    for field, value in changes.items():
        setattr(task, field, value)
    db.commit()
    return task


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int, user: CurrentUser, db: DbSession) -> Response:
    task = _get_visible_task(db, user, task_id)
    if user.role != Role.ADMIN and task.owner_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the task owner or an admin can delete it")
    db.delete(task)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
