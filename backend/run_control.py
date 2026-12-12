from __future__ import annotations

import os
import queue
import signal
import subprocess
import threading
import time


class RunCancelled(Exception):
    pass


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise RunCancelled()


def provider_chunks(factory, cancel):
    def read():
        check_cancel(cancel)
        stream = factory()
        try:
            for item in stream:
                check_cancel(cancel)
                yield item
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()

    if cancel is None:
        yield from read()
        return

    items = queue.Queue(maxsize=32)

    def put(item):
        while not cancel.is_set():
            try:
                items.put(item, timeout=0.1)
                return
            except queue.Full:
                continue

    def produce():
        try:
            for item in read():
                put(("chunk", item))
            put(("done", None))
        except Exception as exc:
            put(("error", exc))

    threading.Thread(target=produce, daemon=True).start()
    while True:
        check_cancel(cancel)
        try:
            kind, item = items.get(timeout=0.1)
        except queue.Empty:
            continue
        if kind == "error":
            raise item
        if kind == "done":
            return
        yield item


def run_command(command, *, cancel=None, timeout, **kwargs):
    check_cancel(cancel)
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors="replace", start_new_session=os.name != "nt", **kwargs) as proc:
        try:
            while True:
                check_cancel(cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                try:
                    stdout, stderr = proc.communicate(timeout=min(0.1, remaining))
                    return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            if os.name == "nt":
                proc.kill()
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            raise
