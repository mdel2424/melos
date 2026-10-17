"""Typed graph traversal and a small relation-aware graph encoder.

Source link prediction is a relatedness diagnostic, never a preference label.
"""

from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np
import sqlalchemy as sa

from .audio import unit
from .catalog import entities, evidence, features, links, relations, stable_id, now


class Graph:
    def __init__(self, cat, nodes=None, include_edges=True):
        self.revision = cat.revision()
        self.nodes = nodes if nodes is not None else {item["id"]: item for item in cat.rows(entities)}
        self.edges = []
        self.adjacency = defaultdict(list)
        if not include_edges:
            return
        resolve, performers = cat.identity_snapshot()
        resolved = {node: resolve(node) for node in self.nodes}
        dates = {row["id"]:row["observed_at"] or "" for row in cat.execute(sa.select(evidence.c.id,evidence.c.observed_at))}
        for row in cat.rows(relations):
            head, tail = resolved[row["head"]], resolved[row["tail"]]
            if head == tail:
                continue
            weight = row["weight"] if row["weight"] is not None else 1 / np.log2((row["rank"] or 1) + 1)
            self.edges.append({**row, "head": head, "tail": tail, "weight": float(np.clip(weight, 0.01, 1))})
        for link in cat.rows(links, role="performer", status="verified"):
            self.edges.append({"id": link["id"], "head": resolved[link["target_id"]], "tail": resolved[link["source_id"]],
                               "kind": "verified_performer", "weight": 1., "evidence_id": link["evidence_id"]})
        # Repeated snapshots of the same source relationship are observations,
        # not independent endorsements. Retain their provenance on one edge.
        groups = defaultdict(list)
        for edge in self.edges:
            groups[edge["head"],edge["tail"],edge["kind"]].append(edge)
        self.edges = []
        for observations in groups.values():
            latest = max(observations,key=lambda edge:(dates.get(edge["evidence_id"],""),edge["id"]))
            self.edges.append({**latest,"observation_ids":sorted(edge["id"] for edge in observations),
                               "evidence_ids":sorted({edge["evidence_id"] for edge in observations})})
        self.edges.sort(key=lambda edge:edge["id"])
        self.adjacency = defaultdict(list)
        for edge in self.edges:
            self.adjacency[edge["head"]].append((edge["tail"], edge, False))
            self.adjacency[edge["tail"]].append((edge["head"], edge, True))

    def traverse(self, seeds, source_weights=None, depth=4, decay=0.65, max_expansions=12000, allowed_kinds=None):
        """Bounded, degree-normalized paths; repeated host plays share credit.

        Returns best paths, not a sum of purported independent endorsements.
        """
        if not 1 <= depth <= 8:
            raise ValueError("Traversal depth must be 1–8")
        source_weights = source_weights or {}
        scores, paths = {}, {}
        frontier = [(seed, 1., [], {seed}) for seed in seeds if seed in self.nodes]
        expansions = 0
        for _ in range(depth):
            next_frontier = []
            for head, strength, path, visited in sorted(frontier, key=lambda item: -item[1])[:1000]:
                for tail, edge, inverse in self.adjacency[head]:
                    if allowed_kinds is not None and edge["kind"] not in allowed_kinds:
                        continue
                    expansions += 1
                    if expansions > max_expansions:
                        return scores, paths
                    if tail in visited:
                        continue
                    relation_weight = source_weights.get(edge["kind"], 1.)
                    if self.nodes[tail]["kind"] in {"curator", "show"}:
                        relation_weight *= source_weights.get(f"node:{tail}", 1.)
                    # Episodes remain nodes; large episodes/curators distribute mass.
                    degree = len(self.adjacency[head])
                    hub_penalty = np.sqrt(max(degree, 1)) if self.nodes[head]["kind"] in {"episode", "show", "curator"} else 1.
                    value = strength * decay * edge["weight"] * relation_weight / hub_penalty
                    step = {"relation_id": edge["id"], "kind": edge["kind"], "from": head, "to": tail,
                            "from_kind": self.nodes[head]["kind"], "to_kind": self.nodes[tail]["kind"],
                            "inverse": inverse, "evidence_id": edge["evidence_id"], "evidence_ids":edge["evidence_ids"]}
                    current = path + [step]
                    if value > scores.get(tail, -1):
                        scores[tail], paths[tail] = value, current
                    next_frontier.append((tail, value, current, visited | {tail}))
            frontier = next_frontier
        for seed in seeds:
            scores.pop(seed, None)
            paths.pop(seed, None)
        return scores, paths


def split_edges(edges, fraction=0.15, salt="melos-context-v1"):
    """Bundle duplicate/reverse observations together, so no held-out edge leaks."""
    if not 0 < fraction < 0.5:
        raise ValueError("Holdout fraction must be between 0 and 0.5")
    train, heldout = [], []
    for edge in edges:
        # Inverse attribution types (artist_has_recording / credited_to) also
        # reveal the same answer, so bundle all types for an entity pair.
        key = stable_id(salt, sorted([edge["head"], edge["tail"]]))
        (heldout if int(key[:8], 16) / 2**32 < fraction else train).append(edge)
    return train, heldout


def node_inputs(nodes, training_edges, width=64):
    """Type/namespace + fixed ID hashes + training-only relation degrees.

    Hashes are nonsemantic scaffolding for neighborhood aggregation. Output
    embeddings are learned on source relationships; no audio is manufactured.
    """
    kinds = sorted({row["kind"] for row in nodes})
    namespaces = sorted({row["namespace"] for row in nodes})
    rels = sorted({row["kind"] for row in training_edges})
    ids = {row["id"]: i for i, row in enumerate(nodes)}
    x = np.zeros((len(nodes), width + len(kinds) + len(namespaces) + 2 * len(rels)), dtype=np.float32)
    for i, node in enumerate(nodes):
        digest = hashlib.shake_256(node["id"].encode()).digest(width)
        x[i, :width] = (np.frombuffer(digest, dtype=np.uint8).astype(np.float32) / 127.5 - 1) / np.sqrt(width)
        x[i, width + kinds.index(node["kind"])] = 1
        x[i, width + len(kinds) + namespaces.index(node["namespace"])] = 1
    offset = width + len(kinds) + len(namespaces)
    for edge in training_edges:
        r = rels.index(edge["kind"])
        x[ids[edge["head"]], offset + r * 2] += 1
        x[ids[edge["tail"]], offset + r * 2 + 1] += 1
    x[:, offset:] = np.log1p(x[:, offset:]) / 5
    return x


def train_context(cat, settings, epochs=100, dimension=64, seed=23):
    import torch
    from torch import nn
    import torch.nn.functional as F
    torch.manual_seed(seed)
    torch.set_num_threads(4)
    graph = Graph(cat)
    nodes = sorted(graph.nodes.values(), key=lambda row: row["id"])
    index = {row["id"]: i for i, row in enumerate(nodes)}
    training, heldout = split_edges(graph.edges)
    if len(training) < 10:
        raise ValueError("At least ten source relationships are needed for a context baseline")
    types = sorted({edge["kind"] for edge in training})
    x = torch.from_numpy(node_inputs(nodes, training))
    messages = []
    for relation in types:
        matching = [e for e in training if e["kind"] == relation]
        for inverse in (False, True):
            heads = torch.tensor([index[e["tail"] if inverse else e["head"]] for e in matching])
            tails = torch.tensor([index[e["head"] if inverse else e["tail"]] for e in matching])
            weights = torch.tensor([e["weight"] for e in matching])
            messages.append((heads, tails, weights))

    class Encoder(nn.Module):
        def __init__(self):
            super().__init__()
            self.input = nn.Linear(x.shape[1], dimension)
            self.self_layers = nn.ModuleList([nn.Linear(dimension, dimension) for _ in range(2)])
            self.layers = nn.ModuleList([nn.ModuleList([nn.Linear(dimension, dimension, bias=False) for _ in messages]) for _ in range(2)])
            self.rel = nn.Parameter(torch.ones(len(types), dimension))

        def forward(self):
            h = F.gelu(self.input(x))
            for self_layer, transforms in zip(self.self_layers, self.layers):
                updated = self_layer(h)
                for transform, (heads, tails, weights) in zip(transforms, messages):
                    aggregate = torch.zeros_like(h)
                    denominator = torch.zeros(len(h))
                    aggregate.index_add_(0, heads, h[tails] * weights[:, None])
                    denominator.index_add_(0, heads, weights)
                    updated = updated + transform(aggregate / denominator.clamp_min(1)[:, None]) / max(len(types), 1)
                h = F.gelu(updated)
            return F.normalize(h, dim=-1)

    model = Encoder()
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.006, weight_decay=0.01)
    # Each contrasted tail must have the correct type. These are sampled
    # unobserved source alternatives, NOT listened-to personal negatives.
    candidates = {kind: torch.tensor([i for i, row in enumerate(nodes) if row["kind"] == kind])
                  for kind in {row["kind"] for row in nodes}}
    heads = torch.tensor([index[e["head"]] for e in training])
    tails = torch.tensor([index[e["tail"]] for e in training])
    relation_index = torch.tensor([types.index(e["kind"]) for e in training])
    positives = defaultdict(set)
    for e in training:
        positives[(index[e["head"]], e["kind"])].add(index[e["tail"]])
    losses = []
    for epoch in range(epochs):
        negative = []
        masks = []
        for edge in training:
            pool = candidates[graph.nodes[edge["tail"]]["kind"]]
            selected = pool[torch.randint(len(pool), (16,))]
            forbidden = positives[(index[edge["head"]], edge["kind"])]
            negative.append(selected)
            masks.append([int(v) in forbidden or int(v) == index[edge["head"]] for v in selected])
        negative, mask = torch.stack(negative), torch.tensor(masks)
        h = model()
        query = h[heads] * model.rel[relation_index]
        positive = (query * h[tails]).sum(-1, keepdim=True)
        contrast = torch.einsum("bd,bnd->bn", query, h[negative]).masked_fill(mask, -100)
        loss = F.cross_entropy(torch.cat([positive, contrast], dim=1) / 0.12, torch.zeros(len(training), dtype=torch.long))
        optimizer.zero_grad()
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 5)
        optimizer.step()
        losses.append(float(loss.detach()))
    with torch.inference_mode():
        embeddings = model().numpy()
        ranks = []
        for edge in heldout:
            if edge["kind"] not in types:
                continue
            head, tail = index[edge["head"]], index[edge["tail"]]
            pool = candidates[graph.nodes[edge["tail"]]["kind"]].numpy()
            scores = (embeddings[head] * model.rel[types.index(edge["kind"])].numpy()) @ embeddings[pool].T
            # Filter other observed answers in both splits for relation diagnostics.
            excluded = {index[e["tail"]] for e in graph.edges if e["head"] == edge["head"] and e["kind"] == edge["kind"] and e["tail"] != edge["tail"]}
            target_score = float((embeddings[head] * model.rel[types.index(edge["kind"])].numpy()) @ embeddings[tail])
            ranks.append(1 + sum(score >= target_score for candidate, score in zip(pool, scores) if candidate not in excluded and candidate not in {head, tail}))
    config = {"epochs": epochs, "dimension": dimension, "seed": seed, "architecture": "two-layer-rgcn-v1",
              "inputs": "type-namespace-id-hash-training-only-degrees", "contrast": "typed-unobserved-source-alternatives",
              "numpy": np.__version__, "torch": torch.__version__, "split": "unordered-entity-pair-all-relation-types-v2"}
    config["edge_order"] = "relation-id-sorted-source-observation-dedup-v1"
    artifact_id = stable_id(graph.revision, config)
    directory = settings.artifacts / "context" / artifact_id
    directory.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(directory / "embeddings.npz", ids=np.array([n["id"] for n in nodes]), vectors=embeddings)
    torch.save(model.state_dict(), directory / "weights.pt")
    report = {"id": artifact_id, "graph_revision": graph.revision, "config": config, "created_at": now(),
              "train_edges": [e["id"] for e in training], "heldout_edges": [e["id"] for e in heldout],
              "message_edges": [e["id"] for e in training], "loss_first": losses[0], "loss_last": losses[-1],
              "heldout_count": len(ranks), "filtered_mrr": float(np.mean(1 / np.array(ranks))) if ranks else None,
              "filtered_hits10": float(np.mean(np.array(ranks) <= 10)) if ranks else None,
              "limitations": "Within-graph source relatedness diagnostic. Not artist-disjoint, discovery quality, originality, or a personal preference evaluation."}
    (directory / "report.json").write_text(json.dumps(report, indent=2))
    cat.add(features, {"id": artifact_id, "entity_id": nodes[0]["id"], "branch": "context", "model": "rgcn-v1",
                       "revision": graph.revision, "config_hash": stable_id(config), "path": str(directory / "embeddings.npz"),
                       "data": {"report": str(directory / "report.json"), "created_at": report["created_at"]}})
    return report


def load_context(cat):
    rows = sorted(cat.rows(features, branch="context"), key=lambda row: row["data"]["created_at"], reverse=True)
    for row in rows:
        if row["revision"] == cat.revision():
            with np.load(row["path"], allow_pickle=False) as data:
                return dict(zip(data["ids"].tolist(), data["vectors"])), row
    return {}, None
