"""
graph_gnn.py — calibrated-simulation oracle-network topology and cascade GNN.

The Etherscan Mainnet export contains no observable entity-to-entity graph:
every one of the 5,000 transactions is addressed to a single contract, so
the raw data forms a star topology rather than a network. This module
therefore builds a calibrated simulated multi-tier topology (entities ->
oracle nodes -> aggregators) matching the architecture described in the
manuscript's system model, with the edge structure simulated but every
per-node feature (U_i, R_i, availability, cost variability) taken from the
real per-entity statistics in data_core.entity_metrics(). This is reported
throughout as a calibrated simulation, not as validation against an
observed network topology; replacing it with a logged, real inter-node
interaction graph from a live multi-oracle deployment is noted as future
work in the manuscript.

CascadeGNN implements Stage 2 of the AUNet predictive pipeline (Eq. cascade
in the manuscript): a two-layer graph convolutional network that propagates
a perturbation at flagged high-risk nodes to produce the cascade signal
Delta U_j consumed by the Stage 3 forecaster.
"""
import numpy as np
import pandas as pd
import torch
import torch.nn as nn


def build_calibrated_topology(em: pd.DataFrame, n_oracle_nodes: int = 12,
                               n_aggregators: int = 3, fan_out: int = 2,
                               seed: int = 7):
    """
    Build a simulated bipartite-ish graph:
      entities (168, real stats) -> oracle nodes (n_oracle_nodes, simulated hubs)
      oracle nodes -> aggregators (n_aggregators, simulated)
    Each entity is (randomly, but seeded/reproducibly) wired to `fan_out`
    oracle nodes; each oracle node is wired to 1 aggregator.
    Returns: node list, adjacency matrix (normalized), node feature matrix,
             entity_idx (positions of real entities in the node list).
    """
    rng = np.random.default_rng(seed)
    n_ent = len(em)
    entity_idx = np.arange(n_ent)
    oracle_idx = np.arange(n_ent, n_ent + n_oracle_nodes)
    agg_idx = np.arange(n_ent + n_oracle_nodes, n_ent + n_oracle_nodes + n_aggregators)
    n_total = n_ent + n_oracle_nodes + n_aggregators

    A = np.zeros((n_total, n_total))
    for e in entity_idx:
        hubs = rng.choice(oracle_idx, size=fan_out, replace=False)
        for h in hubs:
            A[e, h] = A[h, e] = 1.0
    oracle_to_agg = rng.integers(0, n_aggregators, size=n_oracle_nodes)
    for o_pos, o in enumerate(oracle_idx):
        a = agg_idx[oracle_to_agg[o_pos]]
        A[o, a] = A[a, o] = 1.0

    # node features: [U_i, R_i, availability, cv_cost] ; oracle/agg nodes get
    # the mean of their connected entities (0 if none yet — filled below)
    feat = np.zeros((n_total, 4))
    feat[entity_idx, 0] = em["U_i"].values
    feat[entity_idx, 1] = em["R_i"].values
    feat[entity_idx, 2] = em["availability"].values
    feat[entity_idx, 3] = em["cv_cost"].values
    for hub in np.concatenate([oracle_idx, agg_idx]):
        neighbors = np.where(A[hub] > 0)[0]
        ent_neighbors = neighbors[neighbors < n_ent]
        if len(ent_neighbors):
            feat[hub] = feat[ent_neighbors].mean(axis=0)

    deg = A.sum(axis=1)
    deg[deg == 0] = 1.0
    D_inv_sqrt = np.diag(1.0 / np.sqrt(deg))
    A_norm = D_inv_sqrt @ (A + np.eye(n_total)) @ D_inv_sqrt

    return dict(A_norm=torch.tensor(A_norm, dtype=torch.float32),
                feat=torch.tensor(feat, dtype=torch.float32),
                entity_idx=entity_idx, oracle_idx=oracle_idx, agg_idx=agg_idx,
                n_total=n_total)


class GCNLayer(nn.Module):
    def __init__(self, in_dim, out_dim):
        super().__init__()
        self.lin = nn.Linear(in_dim, out_dim)

    def forward(self, A_norm, H):
        return torch.relu(self.lin(A_norm @ H))


class CascadeGNN(nn.Module):
    """Two-layer GCN producing node embeddings used for cascade propagation."""
    def __init__(self, in_dim=4, hidden=16, out_dim=8):
        super().__init__()
        self.l1 = GCNLayer(in_dim, hidden)
        self.l2 = GCNLayer(hidden, out_dim)

    def forward(self, A_norm, H):
        h = self.l1(A_norm, H)
        h = self.l2(A_norm, h)
        return h


def cascade_impact(gnn: CascadeGNN, topo: dict, flagged_entity_positions: list,
                    delta_fail: float = 1.0) -> np.ndarray:
    """
    Eq. (cascade): Delta U_j = || h_j_perturbed - h_j_baseline ||_2
    Perturbs the feature vector of each flagged high-risk entity
    (x_i += delta_fail, applied to the U_i channel) and measures the resulting
    change in every other node's GNN embedding after message passing.
    """
    A_norm, feat = topo["A_norm"], topo["feat"]
    with torch.no_grad():
        h_base = gnn(A_norm, feat)
        feat_pert = feat.clone()
        feat_pert[flagged_entity_positions, 0] += delta_fail  # perturb U_i channel
        h_pert = gnn(A_norm, feat_pert)
        delta_u = torch.norm(h_pert - h_base, dim=1).numpy()
    return delta_u


if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    from data_core import load, entity_metrics

    path = sys.argv[1] if len(sys.argv) > 1 else "mainnettransactions.csv"
    df = load(path)
    em = entity_metrics(df)
    topo = build_calibrated_topology(em)
    torch.manual_seed(0)
    gnn = CascadeGNN()
    # flag the top-2 highest-U_i entities as a smoke test
    flagged = list(em.sort_values("U_i", ascending=False).index[:2])
    delta_u = cascade_impact(gnn, topo, flagged)
    n_ent = len(em)
    print(f"nodes total={topo['n_total']}  entities={n_ent}  flagged={flagged}")
    print("Top-10 cascade-exposed entities (Delta U_j, excluding the flagged nodes themselves):")
    du_ent = delta_u[:n_ent].copy()
    du_ent[flagged] = -1
    order = np.argsort(-du_ent)[:10]
    for pos in order:
        print(f"  entity[{pos}] delta_U={du_ent[pos]:.4f}  shares_hub_with_flagged="
              f"{bool(topo['A_norm'][pos, topo['oracle_idx']].numpy().any())}")
