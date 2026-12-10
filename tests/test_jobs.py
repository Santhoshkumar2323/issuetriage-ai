from types import SimpleNamespace

import pytest

import app.jobs as jobs


class FakeRedis:
    def __init__(self):
        self.keys = set()

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.keys:
            return None
        self.keys.add(key)
        return True

    async def delete(self, key):
        self.keys.discard(key)


class FakeDb:
    def __init__(self, rowcount, fail):
        self.rowcount, self.fail, self.calls = rowcount, fail, 0

    def __call__(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement):
        self.calls += 1
        if self.fail:
            raise RuntimeError("database down")
        return SimpleNamespace(rowcount=self.rowcount)

    async def commit(self):
        return None


class FakePool:
    def __init__(self):
        self.queued = []

    async def enqueue_job(self, name, *args):
        self.queued.append((name, args))
        return SimpleNamespace(job_id=f"job-{len(self.queued)}")


@pytest.fixture
def wire(monkeypatch):
    def build(rowcount=1, fail=False):
        redis, db = FakeRedis(), FakeDb(rowcount, fail)

        async def get_pool():
            return redis

        monkeypatch.setattr(jobs, "get_pool", get_pool)
        monkeypatch.setattr(jobs, "SessionLocal", db)
        return redis, db

    return build


@pytest.fixture
def queue(monkeypatch):
    pool = FakePool()
    pool.first = True

    async def get_pool():
        return pool

    async def first_delivery(delivery_id):
        return pool.first

    monkeypatch.setattr(jobs, "get_pool", get_pool)
    monkeypatch.setattr(jobs, "first_delivery", first_delivery)
    return pool


def test_backoff_doubles_then_stops_at_120():
    waits = [jobs.backoff_seconds(n) for n in (1, 2, 3, 4, 5, 6, 10)]
    assert waits == [5, 10, 20, 40, 80, 120, 120]


async def test_new_delivery_is_accepted(wire):
    redis, db = wire()
    assert await jobs.first_delivery("a") is True
    assert redis.keys == {"delivery:a"}
    assert db.calls == 1


async def test_repeat_is_stopped_by_redis_without_touching_the_database(wire):
    redis, db = wire()
    await jobs.first_delivery("a")
    assert await jobs.first_delivery("a") is False
    assert db.calls == 1


async def test_repeat_is_stopped_by_the_database_after_redis_is_wiped(wire):
    redis, db = wire(rowcount=0)
    assert await jobs.first_delivery("a") is False
    assert db.calls == 1


async def test_database_error_releases_the_redis_key(wire):
    redis, db = wire(fail=True)
    with pytest.raises(RuntimeError):
        await jobs.first_delivery("a")
    assert redis.keys == set()


async def test_repeated_delivery_queues_nothing(queue):
    queue.first = False
    assert await jobs.enqueue_triage("o/r", 5, True, "delivery-1") is None
    assert queue.queued == []


async def test_new_delivery_queues_one_job(queue):
    assert await jobs.enqueue_triage("o/r", 5, True, "delivery-1") == "job-1"
    assert await jobs.enqueue_triage("o/r", 6) == "job-2"
    expected = [("triage_job", ("o/r", 5, True)), ("triage_job", ("o/r", 6, False))]
    assert queue.queued == expected