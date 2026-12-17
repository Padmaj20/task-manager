"""Task routes and the role rules.

  user    : create; see/edit tasks they own or are assigned; delete only their own; cannot assign.
  manager : see/edit ALL tasks; assign (to active users only); delete only their own.
  admin   : everything, including deleting any task.
"""
import pytest

from app.models.task import Task, TaskPriority, TaskStatus


def _post(client, headers, **body):
    return client.post("/tasks", headers=headers, json={"title": "A task", **body})


# ================================================================ create

def test_creating_a_task_needs_a_token(client):
    assert client.post("/tasks", json={"title": "x"}).status_code == 401


@pytest.mark.parametrize("actor", ["alice", "manager", "admin"])
def test_every_role_can_create_a_task_and_becomes_its_owner(client, auth, request, actor):
    user = request.getfixturevalue(actor)
    response = _post(client, auth(user), title="  Write report  ")
    assert response.status_code == 201
    body = response.json()
    assert body["owner_id"] == user.id
    assert body["title"] == "Write report"  # trimmed


def test_new_task_gets_documented_defaults(client, auth, alice):
    body = _post(client, auth(alice)).json()
    assert body["status"] == "todo"
    assert body["priority"] == "medium"
    assert body["description"] is None and body["due_date"] is None and body["assignee_id"] is None
    assert body["created_at"] and body["updated_at"]


def test_all_fields_are_stored(client, auth, alice, db):
    response = _post(
        client, auth(alice), description="details", status="in_progress", priority="high", due_date="2027-02-01"
    )
    assert response.status_code == 201
    task = db.get(Task, response.json()["id"])
    assert (task.status, task.priority, str(task.due_date)) == (TaskStatus.IN_PROGRESS, TaskPriority.HIGH, "2027-02-01")


@pytest.mark.parametrize(
    "bad",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "x" * 201},
        {"description": "x" * 5001},
        {"status": "finished"},
        {"priority": "urgent"},
        {"due_date": "tomorrow"},
        {"assignee_id": "abc"},
    ],
)
def test_invalid_task_data_is_422(client, auth, alice, bad):
    assert _post(client, auth(alice), **bad).status_code == 422


def test_missing_title_is_422(client, auth, alice):
    assert client.post("/tasks", headers=auth(alice), json={}).status_code == 422


def test_user_cannot_set_an_assignee_even_to_themselves(client, auth, alice, bob):
    assert _post(client, auth(alice), assignee_id=bob.id).status_code == 403
    assert _post(client, auth(alice), assignee_id=alice.id).status_code == 403


@pytest.mark.parametrize("actor", ["manager", "admin"])
def test_manager_and_admin_can_assign_on_create(client, auth, request, actor, bob):
    response = _post(client, auth(request.getfixturevalue(actor)), assignee_id=bob.id)
    assert response.status_code == 201
    assert response.json()["assignee_id"] == bob.id


@pytest.mark.parametrize("who", ["manager", "other_manager", "admin", "disabled", "missing"])
def test_assignee_must_be_an_existing_active_user(client, auth, manager, other_manager, admin, make_user, who):
    target = {
        "manager": manager.id,
        "other_manager": other_manager.id,
        "admin": admin.id,
        "disabled": make_user("off@example.com", is_active=False).id,
        "missing": 999_999,
    }[who]
    response = _post(client, auth(manager), assignee_id=target)
    assert response.status_code == 422
    assert response.json() == {"detail": "Assignee must be an existing, active user"}


# ================================================================ read one

@pytest.mark.parametrize(
    ("actor", "expected"), [("alice", 200), ("manager", 200), ("admin", 200), ("bob", 404)]
)
def test_who_can_read_a_task_owned_by_alice(client, auth, request, make_task, alice, actor, expected):
    task = make_task(alice)
    user = request.getfixturevalue(actor)
    assert client.get(f"/tasks/{task.id}", headers=auth(user)).status_code == expected


def test_assignee_can_read_the_task(client, auth, make_task, alice, bob):
    task = make_task(alice, assignee=bob)
    assert client.get(f"/tasks/{task.id}", headers=auth(bob)).status_code == 200


def test_missing_task_is_404_and_bad_id_is_422(client, auth, alice):
    assert client.get("/tasks/999999", headers=auth(alice)).status_code == 404
    assert client.get("/tasks/abc", headers=auth(alice)).status_code == 422


def test_reading_needs_a_token(client, make_task, alice):
    assert client.get(f"/tasks/{make_task(alice).id}").status_code == 401


# ================================================================ list

def test_user_list_has_only_own_and_assigned_tasks(client, auth, make_task, alice, bob, manager):
    mine = make_task(alice, "mine")
    assigned = make_task(manager, "assigned to alice", assignee=alice)
    make_task(bob, "someone else's")
    make_task(manager, "manager's own")
    titles = {t["title"] for t in client.get("/tasks", headers=auth(alice)).json()}
    assert titles == {mine.title, assigned.title}


@pytest.mark.parametrize("actor", ["manager", "admin"])
def test_manager_and_admin_list_everything(client, auth, request, make_task, alice, bob, actor):
    make_task(alice)
    make_task(bob)
    assert len(client.get("/tasks", headers=auth(request.getfixturevalue(actor))).json()) == 2


def test_user_with_no_tasks_gets_an_empty_list(client, auth, make_task, alice, bob):
    make_task(alice)
    assert client.get("/tasks", headers=auth(bob)).json() == []


def test_list_is_newest_first(client, auth, make_task, alice):
    first, second, third = (make_task(alice, f"t{i}") for i in range(3))
    ids = [t["id"] for t in client.get("/tasks", headers=auth(alice)).json()]
    assert ids == [third.id, second.id, first.id]


def test_list_filters(client, auth, make_task, manager, alice, bob):
    make_task(alice, "a", status=TaskStatus.DONE, priority=TaskPriority.HIGH, assignee=bob)
    make_task(alice, "b", status=TaskStatus.TODO, priority=TaskPriority.LOW)
    headers = auth(manager)

    def titles(**params):
        return sorted(t["title"] for t in client.get("/tasks", headers=headers, params=params).json())

    assert titles(status="done") == ["a"]
    assert titles(status="todo") == ["b"]
    assert titles(priority="high") == ["a"]
    assert titles(assignee_id=bob.id) == ["a"]
    assert titles(status="done", priority="low") == []


def test_list_paging(client, auth, make_task, alice):
    for i in range(5):
        make_task(alice, f"t{i}")
    headers = auth(alice)
    page1 = client.get("/tasks", headers=headers, params={"limit": 2}).json()
    page2 = client.get("/tasks", headers=headers, params={"limit": 2, "offset": 2}).json()
    page3 = client.get("/tasks", headers=headers, params={"limit": 2, "offset": 4}).json()
    assert [len(page1), len(page2), len(page3)] == [2, 2, 1]
    assert len({t["id"] for t in page1 + page2 + page3}) == 5


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"status": "finished"}, {"priority": "urgent"}]
)
def test_invalid_list_params_are_422(client, auth, alice, params):
    assert client.get("/tasks", headers=auth(alice), params=params).status_code == 422


def test_listing_needs_a_token(client):
    assert client.get("/tasks").status_code == 401


# ================================================================ update

def test_owner_can_update_and_unsent_fields_are_untouched(client, auth, make_task, alice):
    task = make_task(alice, "old", description="keep me", priority=TaskPriority.HIGH)
    response = client.patch(f"/tasks/{task.id}", headers=auth(alice), json={"status": "in_progress"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "in_progress"
    assert (body["title"], body["description"], body["priority"]) == ("old", "keep me", "high")


def test_update_changes_updated_at(client, auth, make_task, alice):
    task = make_task(alice)
    body = client.patch(f"/tasks/{task.id}", headers=auth(alice), json={"title": "new"}).json()
    assert body["updated_at"] > body["created_at"]


def test_assignee_can_edit_the_task(client, auth, make_task, alice, bob):
    task = make_task(alice, assignee=bob)
    response = client.patch(f"/tasks/{task.id}", headers=auth(bob), json={"status": "done"})
    assert response.status_code == 200 and response.json()["status"] == "done"


def test_nullable_fields_can_be_cleared(client, auth, make_task, alice):
    task = make_task(alice, description="d", due_date="2027-01-01")
    body = client.patch(
        f"/tasks/{task.id}", headers=auth(alice), json={"description": None, "due_date": None}
    ).json()
    assert body["description"] is None and body["due_date"] is None


@pytest.mark.parametrize("actor", ["manager", "admin"])
def test_manager_and_admin_can_edit_anyones_task(client, auth, request, make_task, alice, actor):
    task = make_task(alice)
    response = client.patch(
        f"/tasks/{task.id}", headers=auth(request.getfixturevalue(actor)), json={"title": "edited"}
    )
    assert response.status_code == 200 and response.json()["title"] == "edited"


def test_unrelated_user_cannot_edit_and_sees_404(client, auth, make_task, alice, bob):
    task = make_task(alice)
    assert client.patch(f"/tasks/{task.id}", headers=auth(bob), json={"title": "hack"}).status_code == 404


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"title": None},
        {"status": None},
        {"priority": None},
        {"title": "  "},
        {"title": "x" * 201},
        {"status": "finished"},
        {"due_date": "tomorrow"},
    ],
)
def test_invalid_updates_are_422(client, auth, make_task, alice, bad):
    task = make_task(alice)
    assert client.patch(f"/tasks/{task.id}", headers=auth(alice), json=bad).status_code == 422


def test_update_title_is_trimmed(client, auth, make_task, alice):
    task = make_task(alice)
    body = client.patch(f"/tasks/{task.id}", headers=auth(alice), json={"title": "  spaced  "}).json()
    assert body["title"] == "spaced"


def test_updating_a_missing_task_is_404(client, auth, alice):
    assert client.patch("/tasks/999999", headers=auth(alice), json={"title": "x"}).status_code == 404


def test_updating_needs_a_token(client, make_task, alice):
    assert client.patch(f"/tasks/{make_task(alice).id}", json={"title": "x"}).status_code == 401


# ---- assigning through update

def test_user_cannot_assign_or_unassign_even_on_their_own_task(client, auth, make_task, alice, bob):
    own = make_task(alice)
    assert client.patch(f"/tasks/{own.id}", headers=auth(alice), json={"assignee_id": bob.id}).status_code == 403
    assigned = make_task(alice, assignee=bob)
    assert client.patch(f"/tasks/{assigned.id}", headers=auth(bob), json={"assignee_id": None}).status_code == 403
    assert client.patch(f"/tasks/{assigned.id}", headers=auth(alice), json={"assignee_id": None}).status_code == 403


@pytest.mark.parametrize("actor", ["manager", "admin"])
def test_manager_and_admin_can_assign_reassign_and_unassign(client, auth, request, make_task, alice, bob, actor):
    headers = auth(request.getfixturevalue(actor))
    task = make_task(alice)
    url = f"/tasks/{task.id}"
    assert client.patch(url, headers=headers, json={"assignee_id": bob.id}).json()["assignee_id"] == bob.id
    assert client.patch(url, headers=headers, json={"assignee_id": alice.id}).json()["assignee_id"] == alice.id
    assert client.patch(url, headers=headers, json={"assignee_id": None}).json()["assignee_id"] is None


@pytest.mark.parametrize("target", ["manager", "other_manager", "admin", "missing"])
def test_update_assignee_must_be_an_active_user(client, auth, make_task, manager, other_manager, admin, alice, target):
    task = make_task(alice)
    ids = {"manager": manager.id, "other_manager": other_manager.id, "admin": admin.id, "missing": 999_999}
    response = client.patch(f"/tasks/{task.id}", headers=auth(manager), json={"assignee_id": ids[target]})
    assert response.status_code == 422


def test_cannot_assign_to_a_disabled_user_via_update(client, auth, make_task, make_user, manager, alice):
    off = make_user("off@example.com", is_active=False)
    task = make_task(alice)
    assert client.patch(f"/tasks/{task.id}", headers=auth(manager), json={"assignee_id": off.id}).status_code == 422


# ================================================================ delete

def test_owner_can_delete_own_task(client, auth, make_task, alice):
    task = make_task(alice)
    assert client.delete(f"/tasks/{task.id}", headers=auth(alice)).status_code == 204
    assert client.get(f"/tasks/{task.id}", headers=auth(alice)).status_code == 404


def test_manager_can_delete_own_task(client, auth, make_task, manager):
    assert client.delete(f"/tasks/{make_task(manager).id}", headers=auth(manager)).status_code == 204


def test_admin_can_delete_any_task(client, auth, make_task, alice, admin):
    assert client.delete(f"/tasks/{make_task(alice).id}", headers=auth(admin)).status_code == 204


def test_manager_cannot_delete_someone_elses_task(client, auth, make_task, alice, manager):
    task = make_task(alice)
    assert client.delete(f"/tasks/{task.id}", headers=auth(manager)).status_code == 403
    assert client.get(f"/tasks/{task.id}", headers=auth(alice)).status_code == 200  # still there


def test_assignee_who_is_not_the_owner_cannot_delete(client, auth, make_task, alice, bob):
    task = make_task(alice, assignee=bob)
    assert client.delete(f"/tasks/{task.id}", headers=auth(bob)).status_code == 403


def test_unrelated_user_sees_404_when_deleting(client, auth, make_task, alice, bob):
    assert client.delete(f"/tasks/{make_task(alice).id}", headers=auth(bob)).status_code == 404


def test_deleting_a_missing_task_is_404(client, auth, alice):
    assert client.delete("/tasks/999999", headers=auth(alice)).status_code == 404


def test_deleting_needs_a_token(client, make_task, alice):
    assert client.delete(f"/tasks/{make_task(alice).id}").status_code == 401
