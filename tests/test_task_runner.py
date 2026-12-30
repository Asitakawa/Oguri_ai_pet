from __future__ import annotations

import threading
import time

from core.task_runner import TaskRunner


def test_same_key_is_deduplicated():
    runner = TaskRunner(max_workers=1)
    gate = threading.Event()
    try:
        first = runner.submit("chat", gate.wait, 2)
        assert first is not None
        assert runner.submit("chat", lambda: None) is None
        assert runner.active_count == 1
    finally:
        gate.set()
        runner.shutdown(wait=True)


def test_key_can_be_submitted_again_after_completion():
    runner = TaskRunner(max_workers=1)
    try:
        future = runner.submit("memory", lambda: 42)
        assert future is not None
        assert future.result(timeout=1) == 42
        # Callback cleanup is asynchronous relative to Future.result().
        for _ in range(20):
            if runner.active_count == 0:
                break
            time.sleep(0.01)
        assert runner.submit("memory", lambda: 43).result(timeout=1) == 43
    finally:
        runner.shutdown(wait=True)


def test_shutdown_rejects_new_tasks():
    runner = TaskRunner()
    runner.shutdown()
    assert runner.submit("after-close", lambda: None) is None
