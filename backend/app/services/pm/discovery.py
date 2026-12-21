"""Model discovery: Inductive Miner (IM and IMf), tree-to-net conversion,
Alpha, Heuristics, start/end activities, DFG.

Owner: discovery track. Rust side lives in ``rust_accel/src/discovery/``.
"""

from __future__ import annotations

import pandas as pd

from app.services.pm.objects import Marking, PetriNet, ProcessTree


def discover_petri_net_inductive(
    df: pd.DataFrame, noise_threshold: float = 0.0,
) -> tuple[PetriNet, Marking, Marking]:
    """IM (``noise_threshold == 0``) or IMf net, same language as pm4py 2.7.22.4."""
    raise NotImplementedError


def discover_process_tree_inductive(df: pd.DataFrame, noise_threshold: float = 0.0) -> ProcessTree:
    raise NotImplementedError


def convert_tree_to_petri_net(tree: ProcessTree) -> tuple[PetriNet, Marking, Marking]:
    raise NotImplementedError
