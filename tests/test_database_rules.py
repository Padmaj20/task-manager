"""Rules enforced by Postgres itself, so they hold even if application code has a bug."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models.task import Task
from app.models.user import User


def test_database_rejects_an_invalid_role(db):
    db.add(User(email="x@example.com", full_name="X", hashed_password="h", role="banana"))
    with pytest.raises(IntegrityError):  # the value reaches Postgres, whose CHECK constraint refuses it
        db.commit()
    db.rollback()


def test_check_constraint_rejects_an_invalid_role_even_in_raw_sql(db):
    with pytest.raises(IntegrityError):
        db.execute(
            text("INSERT INTO users (email, full_name, hashed_password, role) VALUES ('x@y.z','X','h','banana')")
        )
    db.rollback()


@pytest.mark.parametrize("column", ["status", "priority"])
def test_check_constraint_rejects_invalid_task_enums_in_raw_sql(db, alice, column):
    with pytest.raises(IntegrityError):
        db.execute(
            text(f"INSERT INTO tasks (title, owner_id, {column}) VALUES ('t', :owner, 'bogus')"), {"owner": alice.id}
        )
    db.rollback()


def test_email_is_unique_at_the_database_level(db, alice):
    db.add(User(email=alice.email, full_name="Dup", hashed_password="h"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_task_cannot_point_at_a_user_that_does_not_exist(db, alice):
    db.add(Task(title="t", owner_id=alice.id, assignee_id=999_999))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_user_who_owns_tasks_cannot_be_deleted(db, alice, make_task):
    make_task(alice)
    db.delete(db.get(User, alice.id))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_deleting_an_assignee_unassigns_the_task_but_keeps_it(db, alice, bob, make_task):
    task = make_task(alice, assignee=bob)
    db.delete(db.get(User, bob.id))
    db.commit()
    db.expire_all()
    assert db.get(Task, task.id).assignee_id is None


def test_new_rows_get_database_defaults(db):
    db.execute(text("INSERT INTO users (email, full_name, hashed_password) VALUES ('d@example.com','D','h')"))
    db.commit()
    user = db.query(User).filter_by(email="d@example.com").one()
    assert user.role.value == "user" and user.is_active is True and user.created_at is not None
