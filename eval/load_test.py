"""Fetch-latency-under-load measurement (deliverable 6's "fetch latency under load on
your prototype, and how you tested it").

Deliberately run against a warm, locally-running, pooled instance of the catalogue API
(http://127.0.0.1:8000 by default) -- NOT the Vercel serverless deployment, since
serverless cold starts would make a p99 measurement meaningless for judging the
design. See plan.md / design note "Ballast and Drift" for why.

Usage: python -m eval.load_test --rps 200 --duration 10 --topics octopus,godzilla,nonexistent-topic-xyz
"""
import argparse
import asyncio
import random
import statistics
import time

import httpx

DEFAULT_URL = "http://127.0.0.1:8000"


async def _one_request(client: httpx.AsyncClient, url: str, topic: str, reader_id: str) -> tuple[float, int]:
    start = time.perf_counter()
    try:
        resp = await client.get(f"{url}/fetch", params={"topic": topic, "reader_id": reader_id})
        status = resp.status_code
    except Exception:
        status = -1
    elapsed_ms = (time.perf_counter() - start) * 1000
    return elapsed_ms, status


async def run_load_test(
    url: str, topics: list[str], target_rps: int, duration_s: int, num_readers: int = 5000
) -> dict:
    latencies: list[float] = []
    statuses: list[int] = []
    interval = 1.0 / target_rps if target_rps > 0 else 0

    # Default httpx limits (100 max connections) become the bottleneck before the
    # server does at a few hundred rps -- this was discovered the hard way (a first
    # run reported p99=52s / 99.5% errors purely from client-side connection-pool
    # queueing, not real server latency; manual single-request curl tests were
    # consistently sub-50ms). Sized generously above target_rps so the client is
    # never the limiting factor.
    limits = httpx.Limits(max_connections=max(target_rps * 3, 100), max_keepalive_connections=max(target_rps, 50))
    async with httpx.AsyncClient(timeout=10.0, limits=limits) as client:
        start = time.monotonic()
        tasks = []

        async def fire():
            topic = random.choice(topics)
            reader_id = f"loadtest-reader-{random.randint(0, num_readers)}"
            elapsed_ms, status = await _one_request(client, url, topic, reader_id)
            latencies.append(elapsed_ms)
            statuses.append(status)

        next_fire = start
        while time.monotonic() - start < duration_s:
            now = time.monotonic()
            if now >= next_fire:
                tasks.append(asyncio.create_task(fire()))
                next_fire += interval
            else:
                await asyncio.sleep(min(0.001, next_fire - now))
        await asyncio.gather(*tasks)

    latencies.sort()
    n = len(latencies)
    success_count = sum(1 for s in statuses if s == 200)

    def pct(p: float) -> float:
        if not latencies:
            return float("nan")
        idx = min(int(len(latencies) * p), len(latencies) - 1)
        return latencies[idx]

    return {
        "requests": n,
        "successes": success_count,
        "errors": n - success_count,
        "p50_ms": round(pct(0.50), 2),
        "p90_ms": round(pct(0.90), 2),
        "p95_ms": round(pct(0.95), 2),
        "p99_ms": round(pct(0.99), 2),
        "max_ms": round(max(latencies), 2) if latencies else None,
        "mean_ms": round(statistics.mean(latencies), 2) if latencies else None,
        "actual_duration_s": duration_s,
        "target_rps": target_rps,
        "achieved_rps": round(n / duration_s, 1),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--rps", type=int, default=200)
    parser.add_argument("--duration", type=int, default=10)
    parser.add_argument("--topics", default="octopus,godzilla,nonexistent-topic-xyz")
    args = parser.parse_args()

    topics = args.topics.split(",")
    result = await run_load_test(args.url, topics, args.rps, args.duration)
    print(f"Load test against {args.url} -- target {args.rps} rps for {args.duration}s, topics={topics}")
    for k, v in result.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    asyncio.run(main())
