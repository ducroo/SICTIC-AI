"""Expose the adapter's existing collection-per-dataset migration explicitly."""
from __future__ import annotations

from lib.datasets.manifest import MANIFEST_FILENAME
from lib.datasets.paths import dataset_location, list_all_dataset_names
from lib.infrastructure.configuration import get_env_var
from lib.infrastructure.qdrant import QdrantAdmin, QdrantAdapter, SPARSE_VECTOR_NAME


def inventory(storage, *, embeddings, admin=None) -> dict:
    from . import file_state

    step = {"version": 1, "embeddings": embeddings, "host": get_env_var("QDRANT_HOST"),
            "target": QdrantAdapter.collection_for("", embeddings),
            "collections": [], "legacy": [], "checks": {}, "backup_paths": [],
            "conflicts": [], "datasets_to_sync": []}
    try:
        admin = admin or QdrantAdmin()
        step["collections"] = sorted(admin.list_collections())
        owners = {}
        for dataset in list_all_dataset_names():
            name = QdrantAdapter.legacy_collection_for(dataset, embeddings)
            if name in owners and owners[name] != dataset:
                raise ValueError(f"Ambiguous legacy collection owner: {name}")
            owners[name] = dataset
        sizes = set()
        for collection in step["collections"]:
            if collection not in owners or collection == step["target"]:
                continue
            info = admin.client.get_collection(collection)
            size = getattr(info.config.params.vectors, "size", None)
            if not size:
                raise ValueError(f"Cannot determine legacy vector size: {collection}")
            sizes.add(size)
            dataset = owners[collection]
            step["legacy"].append({"collection": collection, "dataset": dataset,
                                   "vector_size": size,
                                   "points": admin.client.count(collection, exact=True).count})
            location = dataset_location(dataset)
            path = f"{location.parsed_rel}/{MANIFEST_FILENAME}"
            step["checks"][path] = file_state(storage, path)
            step["backup_paths"].append(path)
            step["datasets_to_sync"].append(dataset)
        if len(sizes) > 1:
            raise ValueError("Legacy collections have different vector dimensions")
        if step["target"] in step["collections"]:
            info = admin.client.get_collection(step["target"])
            params = info.config.params
            step["shared"] = {"vector_size": getattr(params.vectors, "size", None),
                              "sparse": sorted((getattr(params, "sparse_vectors", None) or {}).keys()),
                              "points": admin.client.count(step["target"], exact=True).count}
            if SPARSE_VECTOR_NAME not in step["shared"]["sparse"]:
                raise ValueError("Shared collection has no BM25 sparse configuration; requires separate repair")
            if sizes and step["shared"]["vector_size"] not in sizes and step["shared"]["points"]:
                raise ValueError("Shared collection dimensions conflict with legacy collections")
    except Exception as error:
        # An unavailable database is an incomplete inventory, never a clean bill.
        step["conflicts"].append({"reason": str(error)})
    step["pending"] = len(step["legacy"])
    step["summary"] = {"legacy_collections": len(step["legacy"]),
                       "datasets_to_reindex": len(step["datasets_to_sync"]),
                       "conflicts": len(step["conflicts"])}
    return step


def apply(step, *, admin=None, record, **_kwargs):
    if not step["legacy"]:
        return
    (admin or QdrantAdmin()).migrate_legacy_layout(step["embeddings"])
    record({"migration": "qdrant_layout", "collections": [r["collection"] for r in step["legacy"]],
            "datasets_to_sync": step["datasets_to_sync"]})
