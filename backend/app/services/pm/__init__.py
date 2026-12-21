"""FlowMiner's own process-mining core.

Replaces pm4py in the app. Data classes live in ``objects``; algorithms are
in the Rust crate ``flowminer_accel`` and wrapped by the modules here. pm4py
is a dev/test dependency only, used as a parity oracle in ``tests/pm_parity``.

The Rust extension is required: there is no pure-Python fallback.
"""

from app.services.pm.objects import (  # noqa: F401
    Marking,
    Operator,
    PetriNet,
    ProcessTree,
    add_arc_from_to,
    net_from_rust,
    net_to_rust,
    tree_from_nested,
    tree_to_nested,
)
