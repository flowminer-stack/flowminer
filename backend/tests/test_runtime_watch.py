"""Memory pressure and unclean stops leave a trace (S-024).

The kernel kills a container that goes past its memory limit with SIGKILL,
so the process can't log anything, and Docker clears the OOMKilled flag when
it restarts the container. RuntimeWatch logs pressure before the kill and
notes on the next start that the last run never shut down.
"""

from __future__ import annotations

import json

import pytest

def _cgroup(tmp_path, *, current, limit, inactive=0, oom=0):
    root = tmp_path / "cg"
    root.mkdir(exist_ok=True)
    (root / "memory.current").write_text(str(current))
    (root / "memory.max").write_text(str(limit))
    (root / "memory.stat").write_text(f"anon 1\ninactive_file {inactive}\n")
    (root / "memory.events").write_text(f"low 0\nhigh 0\nmax 0\noom 0\noom_kill {oom}\n")
    return root


MIB = 1024 * 1024


def test_memory_is_the_working_set_not_the_file_cache(tmp_path):
    from app.services.infra.runtime_watch import read_memory

    root = _cgroup(tmp_path, current=900 * MIB, limit=1000 * MIB, inactive=600 * MIB)
    sample = read_memory(root, tmp_path / "no-v1")
    assert sample.used_bytes == 300 * MIB
    assert sample.limit_bytes == 1000 * MIB
    assert sample.fraction == pytest.approx(0.3)


def test_no_limit_means_no_fraction(tmp_path):
    from app.services.infra.runtime_watch import read_memory

    root = _cgroup(tmp_path, current=10 * MIB, limit="max")
    sample = read_memory(root, tmp_path / "no-v1")
    assert sample.limit_bytes is None and sample.fraction is None


def test_outside_a_cgroup_nothing_is_read(tmp_path):
    from app.services.infra.runtime_watch import read_memory

    assert read_memory(tmp_path / "a", tmp_path / "b") is None


def _watch(tmp_path, readings, *, run_id=1000.0, host="box"):
    """A RuntimeWatch whose memory reader returns ``readings`` in order."""
    from app.services.infra.runtime_watch import MemorySample, RuntimeWatch

    queue = list(readings)
    clock = {"now": 5000.0}

    def reader():
        used, limit, oom = queue[0] if len(queue) == 1 else queue.pop(0)
        return MemorySample(used * MIB, limit * MIB, oom)

    watch = RuntimeWatch(
        "api", tmp_path / "rt", hostname=host, reader=reader,
        started_at=lambda: run_id, clock=lambda: clock["now"], sample_seconds=3600,
    )
    return watch, clock


def test_pressure_is_logged_at_85_and_95_percent(tmp_path, caplog):
    watch, clock = _watch(tmp_path, [(100, 1000, 0)] * 2 + [(880, 1000, 0), (960, 1000, 0)])
    watch.start()
    try:
        with caplog.at_level("WARNING"):
            watch.sample()  # 10 percent: silent (consumes the second reading)
            assert not [r for r in caplog.records if "Memory pressure" in r.getMessage()]
            watch.sample()  # 88 percent: warning
            clock["now"] += 1
            watch.sample()  # 96 percent: error
    finally:
        watch.stop()
    pressure = [r for r in caplog.records if "Memory pressure" in r.getMessage()]
    assert [r.levelname for r in pressure] == ["WARNING", "ERROR"]
    assert "88 percent" in pressure[0].getMessage() and "96 percent" in pressure[1].getMessage()


def test_pressure_is_not_repeated_every_sample(tmp_path, caplog):
    watch, clock = _watch(tmp_path, [(900, 1000, 0)])
    watch.start()
    try:
        with caplog.at_level("WARNING"):
            for _ in range(5):
                clock["now"] += 15
                watch.sample()
    finally:
        watch.stop()
    assert len([r for r in caplog.records if "Memory pressure" in r.getMessage()]) == 1


def test_a_kernel_oom_kill_is_logged_once(tmp_path, caplog):
    watch, _ = _watch(tmp_path, [(100, 1000, 0), (100, 1000, 0), (100, 1000, 1), (100, 1000, 1)])
    watch.start()
    try:
        with caplog.at_level("ERROR"):
            for _ in range(3):
                watch.sample()
    finally:
        watch.stop()
    kills = [r for r in caplog.records if "killed 1" in r.getMessage() or "killed 1 " in r.getMessage()
             or "The kernel killed" in r.getMessage()]
    assert len(kills) == 1


def test_a_clean_restart_logs_nothing_and_counts_nothing(tmp_path, caplog):
    first, _ = _watch(tmp_path, [(100, 1000, 0)], run_id=1000.0)
    first.start()
    first.stop()
    second, _ = _watch(tmp_path, [(100, 1000, 0)], run_id=2000.0)
    with caplog.at_level("ERROR"):
        second.start()
    second.stop()
    assert not caplog.records
    marker = json.loads(next((tmp_path / "rt").glob("*.json")).read_text())
    assert marker["unclean_exits"] == 0 and marker["clean"] is True


def test_a_run_that_never_shut_down_is_reported_by_the_next_one(tmp_path, caplog):
    first, clock = _watch(tmp_path, [(100, 1000, 0), (950, 1000, 0)], run_id=1000.0)
    first.start()
    first.sample()  # the last reading before the kill: 950 of 1000 MiB
    # No stop(): the process was killed. A new container starts a minute later.
    second, clock2 = _watch(tmp_path, [(100, 1000, 0)], run_id=2000.0)
    clock2["now"] = clock["now"] + 60
    with caplog.at_level("ERROR"):
        second.start()
    try:
        message = next(r.getMessage() for r in caplog.records if "did not shut down cleanly" in r.getMessage())
    finally:
        second.stop()
    assert "950 MiB of 1000 MiB" in message
    assert "docs/ops/memory.md" in message
    marker = json.loads(next((tmp_path / "rt").glob("*.json")).read_text())
    assert marker["unclean_exits"] == 1 and marker["last_unclean_at"] == clock2["now"]


def test_a_second_process_of_the_same_run_is_not_an_unclean_exit(tmp_path, caplog):
    """WEB_CONCURRENCY above 1 starts several processes in one container."""
    first, _ = _watch(tmp_path, [(100, 1000, 0)], run_id=1000.0)
    first.start()
    sibling, _ = _watch(tmp_path, [(100, 1000, 0)], run_id=1000.0)
    with caplog.at_level("ERROR"):
        sibling.start()
    sibling.stop()
    first.stop()
    assert not caplog.records


def test_the_doctor_reads_the_markers(tmp_path):
    from app.services.infra.runtime_watch import read_markers

    first, _ = _watch(tmp_path, [(100, 1000, 0)], run_id=1000.0)
    first.start()
    second, _ = _watch(tmp_path, [(100, 1000, 0)], run_id=2000.0)
    second.start()
    second.stop()
    markers = read_markers(tmp_path / "rt")
    assert len(markers) == 1 and markers[0]["unclean_exits"] == 1
    assert markers[0]["last_unclean_memory"] == [100 * MIB, 1000 * MIB]




def test_a_forked_child_cannot_end_the_watch(tmp_path):
    """A Celery pool process inherits the watch object. Its shutdown must not
    mark the container's run as clean while the main process still runs."""
    watch, _ = _watch(tmp_path, [(100, 1000, 0)])
    watch.start()
    try:
        watch._pid = watch._pid + 1  # as if this were the child
        watch.stop()
        marker = json.loads(next((tmp_path / "rt").glob("*.json")).read_text())
        assert marker["clean"] is False
    finally:
        watch._pid = watch._pid - 1
        watch.stop()
    marker = json.loads(next((tmp_path / "rt").glob("*.json")).read_text())
    assert marker["clean"] is True
