"""Opt-in browser regression. Requires frontend dependencies, Chrome and Python Playwright."""
import multiprocessing
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"


def serve(port, ready, stop, started, release, hold_attempt):
    import uvicorn
    from backend.app.main import app
    from backend.app.api.research_tasks import CheckpointExecutor

    api = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="warning"))
    compute = CheckpointExecutor._compute

    def hold_attempt_for_test(self, run, current, step, deadline):
        if current.usage.steps == hold_attempt:
            started.set()
            if not release.wait(20):
                raise TimeoutError()
        return compute(self, run, current, step, deadline)

    def control():
        while not api.started and not stop.wait(.05):
            pass
        if api.started:
            ready.set()
        stop.wait()
        api.should_exit = True

    threading.Thread(target=control, daemon=True).start()
    with patch.object(CheckpointExecutor, "_compute", hold_attempt_for_test):
        api.run()


class TestBackend:
    def __init__(self, port):
        self.port = port
        self.context = multiprocessing.get_context("spawn")
        self.worker = None

    def start(self, hold_attempt=1):
        ready, self.stop, self.started, self.release = [self.context.Event() for _ in range(4)]
        self.worker = self.context.Process(target=serve, args=(
            self.port, ready, self.stop, self.started, self.release, hold_attempt))
        self.worker.start()
        for _ in range(300):
            if ready.wait(.1):
                return self.worker.pid
            if not self.worker.is_alive():
                raise RuntimeError("API process exited during startup")
        raise TimeoutError("API did not start")

    def crash(self):
        # Kill only this test's Uvicorn child. Never reuse its synchronization objects.
        worker = self.worker
        assert worker.is_alive() and self.started.is_set()
        worker.kill()
        worker.join(5)
        assert not worker.is_alive() and worker.exitcode != 0
        self.worker = None

    def close(self):
        if self.worker is None:
            return
        worker, self.worker = self.worker, None
        self.release.set()
        self.stop.set()
        worker.join(12)
        if worker.is_alive():
            worker.terminate()
            worker.join(5)
            raise TimeoutError("API did not shut down cleanly")
        assert worker.exitcode == 0, worker.exitcode


def exercise(browser, store, executor, mode, api):
    from playwright.sync_api import expect
    from schemas.research import ResearchRun
    from schemas.research_tasks import ResearchTaskCreate

    rid = uuid4().hex
    store.save(ResearchRun(id=rid, topic="Coverage", plan=[]))
    task = executor.create(rid, ResearchTaskCreate(question="coverage"))
    api.started.clear()
    api.release.clear()

    def click(page, label):
        page.get_by_role("button", name=label, exact=True).click()

    a, b = browser.new_page(), browser.new_page()
    calls = []
    errors = []
    try:
        for page in (a, b):
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(8000)
            page.goto(f"http://{HOST}:3000/?run={rid}&stage=tasks", wait_until="networkidle", timeout=90000)
            expect(page.locator(".task-state")).to_contain_text("0 / 24")
        a.on("request", lambda r: calls.append(r.url) if r.method == "POST" and "/next?" in r.url else None)
        click(a, mode)
        assert api.started.wait(5), "Step did not start"
        click(b, "Refresh task")
        expect(b.locator(".task-state")).to_contain_text("running")
        b.get_by_text("Task limits and budget", exact=True).click()
        b.get_by_label("Maximum step attempts").fill("25")
        click(b, "Increase task limits")
        expect(b.locator(".task-state")).to_contain_text("1 / 25")
        api.release.set()
        expect(a.get_by_text("Shared limits changed", exact=False)).to_be_visible()
        expect(a.locator(".task-state")).to_contain_text("1 / 25")
        saved = executor.snapshot(rid, task.id)
        assert len(calls) == 1 and saved.steps[0].status == "completed"
        old_pid = api.worker.pid
        api.close()
        new_pid = api.start()
        assert old_pid != new_pid
        url = f"http://{HOST}:{api.port}/api/research/runs/{rid}/tasks/{task.id}"
        restored = a.request.get(url)
        assert restored.ok, restored.status
        record = restored.json()
        for field in ("id", "status", "budget", "usage", "steps", "events"):
            assert record[field] == saved.model_dump(mode="json")[field], field
        print("Restart verified", old_pid, "->", new_pid, flush=True)
        # B still displays the running lease. Its stale retry must not start step two.
        with b.expect_response(lambda r: r.request.method == "POST" and "/next?" in r.url) as response:
            click(b, "Run next step")
        assert response.value.status == 409
        expect(b.get_by_text("Checkpoint changed", exact=False)).to_be_visible()
        expect(b.get_by_role("button", name="Run next step", exact=True)).to_be_disabled()
        assert executor.snapshot(rid, task.id) == saved
        a.reload(wait_until="networkidle")
        expect(a.locator(".task-state")).to_contain_text("1 / 25")
        click(a, "Run next step")
        expect(a.locator(".task-state")).to_contain_text("2 / 25")
        click(b, "Refresh task")
        expect(b.locator(".task-state")).to_contain_text("2 / 25")
        expect(b.get_by_text("Checkpoint changed", exact=False)).not_to_be_visible()
        final = executor.snapshot(rid, task.id)
        assert len(calls) == 2 and final.steps[0] == saved.steps[0]
        assert final.steps[1].status == "completed" and final.usage.steps == 2
        assert not errors, errors
        print("PASS", mode, flush=True)
    finally:
        api.release.set()
        a.close()
        b.close()


def exercise_crash(browser, store, executor, api):
    from playwright.sync_api import expect
    from schemas.research import ResearchRun
    from schemas.research_tasks import ResearchTaskCreate, TaskBudget

    def click(page, label):
        page.get_by_role("button", name=label, exact=True).click()

    api.close()
    api.start(hold_attempt=2)
    cases = []
    for limit in (4, 2):
        rid = uuid4().hex
        store.save(ResearchRun(id=rid, topic="Recovery", plan=[]))
        task = executor.create(rid, ResearchTaskCreate(question="coverage", budget=TaskBudget(max_steps=limit)))
        page = browser.new_page()
        page.set_default_timeout(8000)
        page.goto(f"http://{HOST}:3000/?run={rid}&stage=tasks", wait_until="networkidle", timeout=90000)
        click(page, "Run next step")
        expect(page.locator(".task-state")).to_contain_text(f"1 / {limit} attempts")
        first = executor.snapshot(rid, task.id)
        assert first.steps[0].status == "completed"
        cases.append((page, first))

    for page, first in cases:
        api.started.clear()
        click(page, "Run next step")
        assert api.started.wait(5)
        active = executor.snapshot(first.run_id, first.id)
        assert active.steps[1].status == "running" and active.usage.steps == 2
    api.crash()
    print("Interrupted two active computations", flush=True)
    api.start(hold_attempt=None)
    pending = []
    for page, first in cases:
        expect(page.get_by_role("button", name="Run next step", exact=True)).to_be_disabled()
        click(page, "Refresh task")
        expect(page.locator(".task-state")).to_contain_text("running")
        click(page, "Suggest next step")
        expect(page.get_by_text("A step is running.", exact=False)).to_be_visible()
        current = executor.snapshot(first.run_id, first.id)
        assert current.steps[0] == first.steps[0] and current.usage.seconds == first.usage.seconds
        click(page, "Run next step")
        expect(page.get_by_role("button", name="Refresh task", exact=True)).to_be_enabled()
        assert executor.snapshot(first.run_id, first.id) == current
        pending.append((page, current))

    # Exercise the real lease timeout without changing the server clock.
    deadline = time.monotonic() + 40
    for page, current in pending:
        url = f"http://{HOST}:{api.port}/api/research/runs/{current.run_id}/tasks/{current.id}"
        while True:
            response = page.request.get(url + "/decision")
            assert response.ok
            advice = response.json()
            if advice["action"] != "wait":
                break
            assert time.monotonic() < deadline, "Lease did not expire"
            time.sleep(.5)
        exhausted = current.budget.max_steps == 2
        assert advice["action"] == ("increase_budget" if exhausted else "review")
        click(page, "Follow offline suggestions")
        expect(page.get_by_text("The step lease expired.", exact=False)).to_be_visible()
        assert executor.snapshot(current.run_id, current.id) == current
        if exhausted:
            page.get_by_text("Task limits and budget", exact=True).click()
            page.get_by_label("Maximum step attempts").fill("4")
            click(page, "Increase task limits")
            expect(page.locator(".task-state")).to_contain_text("2 / 4 attempts")
        click(page, "Run next step")
        expect(page.locator(".task-state")).to_contain_text("3 / 4 attempts")
        final = executor.snapshot(current.run_id, current.id)
        assert final.steps[0] == current.steps[0]
        assert final.steps[1].status == "completed" and final.steps[1].attempts == 2
        assert final.usage.steps == 3 and final.usage.seconds >= current.usage.seconds + 30
        assert sum(event.type == "lease_recovered" for event in final.events) == 1
        stale = page.request.post(url + "/next?expected_checkpoint=running:2/4:60:30/0:0:0")
        assert stale.status == 409
        page.reload(wait_until="networkidle")
        expect(page.locator(".task-state")).to_contain_text("3 / 4 attempts")
        assert executor.snapshot(current.run_id, current.id) == final
        print("PASS crash recovery, initial step limit", current.budget.max_steps, flush=True)
        page.close()


def main(tmp):
    sys.path.insert(0, str(ROOT))
    os.environ.update(PYTHON_DOTENV_DISABLED="1", AUTORESEARCH_STORAGE="sqlite",
                      AUTORESEARCH_DATA_ROOT=tmp, AUTORESEARCH_DEPLOYMENT="0",
                      AUTORESEARCH_ALLOWED_ORIGINS=f"http://{HOST}:3000")
    from playwright.sync_api import sync_playwright
    from services.sqlite_store import SQLiteResearchStore
    from services.research_tasks import ResearchTaskExecutor

    store = SQLiteResearchStore(Path(tmp) / "users" / "local")
    executor = ResearchTaskExecutor(store)
    with socket.socket() as probe:
        probe.bind((HOST, 3000))
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    api = TestBackend(port)
    ui = None
    try:
        api.start()
        env = dict(os.environ, NEXT_TELEMETRY_DISABLED="1", NEXT_PUBLIC_API_BASE_URL=f"http://{HOST}:{port}")
        ui = subprocess.Popen(["node", "node_modules/next/dist/bin/next", "dev", "--webpack",
                               "-H", HOST, "-p", "3000"], cwd=ROOT / "frontend", env=env, stdin=subprocess.PIPE)
        for _ in range(300):
            if ui.poll() is not None or not api.worker.is_alive():
                raise RuntimeError("Test server exited")
            with socket.socket() as probe:
                probe.settimeout(.2)
                if probe.connect_ex((HOST, 3000)) == 0:
                    break
            time.sleep(.1)
        else:
            raise TimeoutError("Test servers did not start")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            try:
                for mode in ("Continue task", "Follow offline suggestions"):
                    exercise(browser, store, executor, mode, api)
                exercise_crash(browser, store, executor, api)
            finally:
                browser.close()
    finally:
        try:
            api.close()
        finally:
            if ui:
                ui.stdin.close()
                try:
                    ui.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    ui.terminate()
                    ui.wait(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        main(temp)
