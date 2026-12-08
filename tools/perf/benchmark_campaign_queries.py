"""Seed a deterministic MongoDB fixture and compare API/query latency before and after indexes."""
import argparse
import json
import math
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import jwt
import requests
from bson import ObjectId
from pymongo import MongoClient


def deterministic_ids(namespace, count):
    return [ObjectId(f"{namespace:08x}{0:010x}{i:06x}") for i in range(count)]


def batched_insert(collection, documents, batch_size=1000):
    batch = []
    for document in documents:
        batch.append(document)
        if len(batch) == batch_size:
            collection.insert_many(batch, ordered=False)
            batch = []
    if batch:
        collection.insert_many(batch, ordered=False)


def stage_names(node):
    stages = []
    if isinstance(node, dict):
        if node.get("stage"):
            stages.append({"stage": node["stage"], "index": node.get("indexName")})
        for value in node.values():
            stages.extend(stage_names(value))
    elif isinstance(node, list):
        for value in node:
            stages.extend(stage_names(value))
    return stages


def explain(collection, query):
    result = collection.database.command(
        "explain",
        {"find": collection.name, "filter": query},
        verbosity="executionStats",
    )
    stats = result["executionStats"]
    return {
        "n_returned": stats["nReturned"],
        "keys_examined": stats["totalKeysExamined"],
        "documents_examined": stats["totalDocsExamined"],
        "execution_time_ms": stats["executionTimeMillis"],
        "stages": stage_names(result.get("queryPlanner", {}).get("winningPlan", {})),
    }


def collection_stats(database, name):
    result = database.command("collStats", name, scale=1)
    return {
        "count": result["count"],
        "logical_size_bytes": result.get("size", 0),
        "total_index_size_bytes": result.get("totalIndexSize", 0),
        "index_sizes_bytes": result.get("indexSizes", {}),
    }


def percentile_metrics(samples, elapsed, concurrency):
    ordered = sorted(samples)
    p95 = ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]
    return {
        "requests": len(samples),
        "concurrency": concurrency,
        "p50_ms": round(statistics.median(samples), 3),
        "p95_ms": round(p95, 3),
        "mean_ms": round(statistics.mean(samples), 3),
        "requests_per_second": round(len(samples) / elapsed, 2),
    }


def benchmark_mongo(query_for_worker, concurrency, requests_count):
    def worker(worker_id):
        query = query_for_worker(worker_id)
        for _ in range(8):
            list(query())
        values = []
        for _ in range(requests_count // concurrency):
            start = time.perf_counter_ns()
            list(query())
            values.append((time.perf_counter_ns() - start) / 1_000_000)
        return values

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        samples = [value for values in pool.map(worker, range(concurrency)) for value in values]
    return percentile_metrics(samples, time.perf_counter() - start, concurrency)


def benchmark_http(request_for_worker, concurrency, requests_count):
    def worker(worker_id):
        with requests.Session() as session:
            request = request_for_worker(worker_id, session)
            for _ in range(8):
                request()
            values = []
            for _ in range(requests_count // concurrency):
                start = time.perf_counter_ns()
                request()
                values.append((time.perf_counter_ns() - start) / 1_000_000)
            return values

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        samples = [value for values in pool.map(worker, range(concurrency)) for value in values]
    return percentile_metrics(samples, time.perf_counter() - start, concurrency)


def get_json(session, url, token):
    response = session.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    response.raise_for_status()
    return response.json()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mongo-uri", default="mongodb://perf-mongo-p1:27017")
    parser.add_argument("--api-url", default="http://perf-api-p1:5000")
    parser.add_argument("--secret-key", default="p1-benchmark-only-secret-key-not-for-production")
    parser.add_argument("--database", default="benchmark_campaign_reads")
    parser.add_argument("--users", type=int, default=2000)
    parser.add_argument("--campaigns", type=int, default=10000)
    parser.add_argument("--assets-per-campaign", type=int, default=10)
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--requests", type=int, default=200)
    args = parser.parse_args()
    if args.requests % args.concurrency:
        parser.error("--requests debe ser divisible por --concurrency")

    client = MongoClient(args.mongo_uri, serverSelectionTimeoutMS=10_000, maxPoolSize=100)
    client.admin.command("ping")
    database = client[args.database]
    for collection_name in ("usuarios", "campanas", "assets"):
        database.drop_collection(collection_name)
    users, campaigns, assets = database.usuarios, database.campanas, database.assets
    user_ids = deterministic_ids(1, args.users)
    campaign_ids = deterministic_ids(2, args.campaigns)
    asset_ids = deterministic_ids(3, args.campaigns * args.assets_per_campaign)

    seed_start = time.perf_counter()
    batched_insert(users, (
        {"_id": uid, "username": f"perf_user_{i:05d}"}
        for i, uid in enumerate(user_ids)
    ))
    batched_insert(campaigns, (
        {
            "_id": campaign_ids[i],
            "nombre": f"Campaña ficticia {i:05d}",
            "descripcion": "Dataset sintético reproducible para perfilado de lecturas.",
            "codigo_invitacion": f"{i:08X}",
            "dm_id": user_ids[i % args.users],
            "jugadores": [user_ids[(i + offset) % args.users] for offset in range(1, 6)],
        }
        for i in range(args.campaigns)
    ))
    batched_insert(assets, (
        {
            "_id": asset_ids[i],
            "usuario_id": user_ids[(i * 31) % args.users],
            "campana_id": campaign_ids[(i // args.assets_per_campaign) % len(campaign_ids)],
            "tipo": "NPC" if i % 2 else "Retrato",
            "estado_aprobacion": ("Aprobado", "Pendiente", "Rechazado")[i % 3],
            "prompt_original": "NPC de prueba",
            "fecha_creacion": datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=i),
        }
        for i in range(args.campaigns * args.assets_per_campaign)
    ))
    campaigns.create_index("codigo_invitacion", unique=True)
    seed_seconds = time.perf_counter() - seed_start

    user_samples = [user_ids[(i * 97) % args.users] for i in range(args.concurrency)]
    campaign_indexes = [(i * 997) % len(campaign_ids) for i in range(args.concurrency)]
    campaign_samples = [campaign_ids[i] for i in campaign_indexes]
    player_samples = [user_ids[(i + 1) % args.users] for i in campaign_indexes]
    now = datetime.now(timezone.utc)
    tokens = {
        uid: jwt.encode(
            {
                "usuario_id": str(uid),
                "iat": now,
                "iss": "the-adventurers-hub",
                "csrf": "benchmark-csrf-token",
                "exp": now + timedelta(minutes=30),
            },
            args.secret_key,
            algorithm="HS256",
        )
        for uid in set(user_samples + player_samples)
    }

    def campaign_query(worker):
        uid = user_samples[worker]
        return lambda: campaigns.find({"$or": [{"dm_id": uid}, {"jugadores": uid}]})

    def personal_assets_query(worker):
        uid = user_samples[worker]
        return lambda: assets.find({"usuario_id": uid})

    def campaign_assets_query(worker):
        campaign_id = campaign_samples[worker]
        return lambda: assets.find({"campana_id": campaign_id, "estado_aprobacion": "Aprobado"})

    api_url = args.api_url.rstrip("/")

    def campaign_api(worker, session):
        token = tokens[user_samples[worker]]
        return lambda: get_json(session, f"{api_url}/api/campanas", token)

    def personal_assets_api(worker, session):
        token = tokens[user_samples[worker]]
        return lambda: get_json(session, f"{api_url}/api/assets", token)

    def campaign_detail_api(worker, session):
        campaign_id = campaign_samples[worker]
        token = tokens[player_samples[worker]]
        return lambda: get_json(session, f"{api_url}/api/campanas/{campaign_id}", token)

    queries = {
        "campaign_list_dm_or_player": (campaigns, {"$or": [{"dm_id": user_samples[0]}, {"jugadores": user_samples[0]}]}, campaign_query),
        "assets_personal_gallery": (assets, {"usuario_id": user_samples[0]}, personal_assets_query),
        "assets_campaign_approved": (assets, {"campana_id": campaign_samples[0], "estado_aprobacion": "Aprobado"}, campaign_assets_query),
    }
    http_queries = {
        "GET /api/campanas": campaign_api,
        "GET /api/assets": personal_assets_api,
        "GET /api/campanas/<id> (jugador)": campaign_detail_api,
    }

    before_explains = {name: explain(coll, query) for name, (coll, query, _) in queries.items()}
    before_stats = {name: collection_stats(database, name) for name in ("campanas", "assets")}
    baseline_mongo = {name: benchmark_mongo(factory, args.concurrency, args.requests) for name, (_, _, factory) in queries.items()}
    baseline_http = {name: benchmark_http(factory, args.concurrency, args.requests) for name, factory in http_queries.items()}

    index_specs = [
        (campaigns, "dm_id"),
        (campaigns, "jugadores"),
        (assets, "usuario_id"),
        (assets, [("campana_id", 1), ("estado_aprobacion", 1)]),
    ]
    index_names = [
        (campaigns, "dm_id_1"),
        (campaigns, "jugadores_1"),
        (assets, "usuario_id_1"),
        (assets, "campana_id_1_estado_aprobacion_1"),
    ]

    def create_candidate_indexes():
        durations = []
        for collection, keys in index_specs:
            start = time.perf_counter_ns()
            collection.create_index(keys)
            durations.append(round((time.perf_counter_ns() - start) / 1_000_000, 3))
        return durations

    build_ms = create_candidate_indexes()
    after_explains = {name: explain(coll, query) for name, (coll, query, _) in queries.items()}
    after_stats = {name: collection_stats(database, name) for name in ("campanas", "assets")}
    indexed_mongo = {name: benchmark_mongo(factory, args.concurrency, args.requests) for name, (_, _, factory) in queries.items()}
    indexed_http = {name: benchmark_http(factory, args.concurrency, args.requests) for name, factory in http_queries.items()}

    for collection, index_name in index_names:
        collection.drop_index(index_name)
    baseline_repeat_explains = {name: explain(coll, query) for name, (coll, query, _) in queries.items()}
    baseline_repeat_mongo = {name: benchmark_mongo(factory, args.concurrency, args.requests) for name, (_, _, factory) in queries.items()}
    baseline_repeat_http = {name: benchmark_http(factory, args.concurrency, args.requests) for name, factory in http_queries.items()}

    rebuild_ms = create_candidate_indexes()
    indexed_repeat_explains = {name: explain(coll, query) for name, (coll, query, _) in queries.items()}
    indexed_repeat_mongo = {name: benchmark_mongo(factory, args.concurrency, args.requests) for name, (_, _, factory) in queries.items()}
    indexed_repeat_http = {name: benchmark_http(factory, args.concurrency, args.requests) for name, factory in http_queries.items()}
    output = {
        "mongodb_version": client.server_info()["version"],
        "python_version": __import__("platform").python_version(),
        "pymongo_version": __import__("pymongo").version,
        "parameters": {key: value for key, value in vars(args).items() if key != "secret_key"},
        "dataset": {
            "users": args.users,
            "campaigns": args.campaigns,
            "assets": args.campaigns * args.assets_per_campaign,
            "assets_per_campaign": args.assets_per_campaign,
            "members_per_campaign_including_dm": 6,
            "assets_approval_distribution": "round-robin: Aprobado, Pendiente, Rechazado",
            "seed_seconds": round(seed_seconds, 3),
        },
        "baseline": {
            "mongo": {"metrics": baseline_mongo, "explain": before_explains, "collections": before_stats},
            "http": baseline_http,
        },
        "baseline_repeat_after_drop": {
            "mongo": {"metrics": baseline_repeat_mongo, "explain": baseline_repeat_explains},
            "http": baseline_repeat_http,
        },
        "candidate_indexes": {
            "names": ["campanas.dm_id_1", "campanas.jugadores_1", "assets.usuario_id_1", "assets.campana_id_1_estado_aprobacion_1"],
            "build_ms": build_ms,
            "mongo": {"metrics": indexed_mongo, "explain": after_explains, "collections": after_stats},
            "http": indexed_http,
            "rebuild_ms": rebuild_ms,
            "mongo_repeat": {"metrics": indexed_repeat_mongo, "explain": indexed_repeat_explains},
            "http_repeat": indexed_repeat_http,
        },
    }
    print(json.dumps(output, indent=2, sort_keys=True))
    client.close()


if __name__ == "__main__":
    main()