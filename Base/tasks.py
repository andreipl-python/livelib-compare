"""
Task management: background task registry, cleanup, SSE streaming.
"""

import queue
import threading
import time

from config import TASK_EXPIRY_SECONDS
from logging_system import log_task_message, log_task_start, log_task_end

# Active tasks registry
tasks = {}


def cleanup_old_tasks():
    """Remove tasks older than TASK_EXPIRY_SECONDS."""
    now = time.time()
    expired = [
        k for k, v in tasks.items() if now - v.get("created", 0) > TASK_EXPIRY_SECONDS
    ]
    for k in expired:
        del tasks[k]


def create_task(task_type=""):
    """Create a new background task with log queue, result holder, and cancel event.

    Returns (task_id, log_queue, result_holder, cancel_event).
    """
    cleanup_old_tasks()
    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}
    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
        "task_type": task_type,
    }
    if task_type:
        log_task_start(task_id, task_type)
    return task_id, log_q, result, cancel_evt


def start_background(target, args):
    """Start a daemon thread for a background task."""
    thread = threading.Thread(target=target, args=args, daemon=True)
    thread.start()
    return thread


def stream_generator(task_id):
    """SSE generator for streaming task logs."""
    if task_id not in tasks:
        return
    task_info = tasks[task_id]
    log_q = task_info["queue"]
    task_type = task_info.get("task_type", "")
    while True:
        try:
            msg = log_q.get(timeout=60)
            if msg == "__DONE__":
                log_task_end(task_id, task_type)
                yield f"data: __DONE__\n\n"
                break
            # Persist every message to log file
            log_task_message(task_id, msg)
            yield f"data: {msg}\n\n"
        except queue.Empty:
            yield f"data: [timeout]\n\n"
            break
