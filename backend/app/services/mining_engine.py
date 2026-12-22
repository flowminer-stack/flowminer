"""
Mining engine that orchestrates all process mining services.
Provides a unified interface for loading event logs and running analyses.
"""

import glob
import hashlib
import logging
import os
import threading
from collections import OrderedDict
from typing import Optional

import pandas as pd

from app.services.ingestion import (
    IngestionService,
    CASE_COL,
    ACTIVITY_COL,
    TIMESTAMP_COL,
    RESOURCE_COL,
    COST_COL,
)
from app.services.pm.parquet import read_parquet, release_unused
from app.services.discovery import DiscoveryService
from app.services.conformance import ConformanceService
from app.services.bottleneck import BottleneckService
from app.services.queue_mining import QueueMiningService
from app.services.variant_analysis import VariantAnalysisService
from app.services.root_cause import RootCauseService
from app.services.statistics import StatisticsService
from app.services.drift import DriftDetector
from app.services.mining import advanced_discovery as _advanced_discovery
from app.services.mining import case_explorer as _case_explorer
from app.services.mining import discovery_views as _discovery_views
from app.services.mining import formal_methods as _formal_methods
from app.services.mining import insights as _insights
from app.services.mining import org_mining as _org_mining
from app.services.mining import performance as _performance
from app.services.mining import simulation as _simulation

logger = logging.getLogger(__name__)

# ── Parsed-DataFrame cache ───────────────────────────────────────────
# Every mining endpoint funnels through load_event_log(); the Redis result
# cache only memoizes (analysis, params) outputs, so distinct analyses on the
# same log each re-parsed the CSV/XES from disk. This in-process LRU keeps the
# last few *normalized* DataFrames (keyed by file path + mtime + column mapping)
# so a dashboard that runs several analyses on one log parses it once. Cache
# hits return a shallow copy (deep=False), which is cheap and safe against the
# common "add a temp column" pattern while still avoiding the re-parse.
_DF_CACHE: "OrderedDict[tuple, pd.DataFrame]" = OrderedDict()
_DF_CACHE_MAX = 2  # bounded so steady memory stays small (≈2 logs)
_DF_CACHE_LOCK = threading.Lock()
# Per-key locks so concurrent cold loads of one log parse it once.
_DF_LOAD_LOCKS: dict[tuple, threading.Lock] = {}


# ── Normalized-DataFrame disk cache (parquet sidecar) ────────────────
# The in-process LRU above only helps WITHIN one process between two analyses
# of the same log. The first parse of a big XES still costs ~1.4 GB transient
# RAM + ~5 s, and it happens fresh in every container (backend, worker) and
# after every restart — which is what pushes the worker (2 GB, concurrency=2)
# toward OOM when scheduled drift/anomaly/report tasks fire together.
#
# So the first time we normalize a log we also persist the result as a parquet
# sidecar next to the source file (which lives in the shared /data/uploads
# volume). Every later load — in ANY container, after ANY restart — becomes a
# read_parquet (~0.5 s, ~250 MB, negligible transient) instead of re-parsing
# the source. The sidecar is keyed by the column mapping (a re-mapping produces
# a different sidecar) and invalidated by source mtime, so it can never serve a
# frame that doesn't match the current mapping.
# Bump when load_event_log's normalization semantics change, so stale parquet
# sidecars regenerate. v2: rows with a null case id are dropped instead of
# becoming a ghost "nan" case. v3: the mapped columns always win over columns
# that already carry a standard name, times are always UTC, and rows without a
# readable time are dropped. v4: dates written as numbers
# (20230102) are read as such, not as 1970.
_NORM_VERSION = 4


def _normalized_sidecar_path(file_path: str, mapping_key: tuple) -> str:
    h = hashlib.sha1(repr((_NORM_VERSION, mapping_key)).encode("utf-8", "replace")).hexdigest()[:12]
    return f"{file_path}.{h}.norm.parquet"


class MiningEngine:
    """
    Orchestration engine for all process mining services.

    Initializes all service instances and provides delegate methods for
    loading event logs, running discovery, conformance checking, bottleneck
    analysis, variant analysis, root cause analysis, and computing statistics.
    """

    def __init__(self):
        self.ingestion_service = IngestionService()
        self.discovery_service = DiscoveryService()
        self.conformance_service = ConformanceService()
        self.bottleneck_service = BottleneckService()
        self.queue_mining_service = QueueMiningService()
        self.variant_service = VariantAnalysisService()
        self.root_cause_service = RootCauseService()
        self.statistics_service = StatisticsService()
        self.drift_detector = DriftDetector()

    def load_event_log(
        self,
        file_path: str,
        case_id_col: str,
        activity_col: str,
        timestamp_col: str,
        resource_col: str = None,
        cost_col: str = None,
    ) -> pd.DataFrame:
        """
        Load and normalize an event log file into a standardized DataFrame.

        Delegates to IngestionService.load_event_log, with two cache layers:
        an mtime-keyed in-process LRU (so repeated analyses in one process don't
        re-parse) and a parquet sidecar on disk (so the expensive first parse of
        a large XES/CSV is reused across containers and restarts). See
        _normalized_sidecar_path.
        """
        try:
            mtime = os.path.getmtime(file_path)
        except OSError:
            mtime = None  # un-stat-able path → don't cache, just parse

        mapping_key = (case_id_col, activity_col, timestamp_col,
                       resource_col, cost_col)
        key = (file_path, mtime, *mapping_key)

        # Layer 1: in-process LRU.
        if mtime is None:
            return self._load_uncached(
                file_path, None, key, mapping_key,
                case_id_col, activity_col, timestamp_col, resource_col, cost_col,
            )
        cached = self._cached_df(key)
        if cached is not None:
            return cached

        # One loader per log at a time. Opening a log page fires several
        # analyses at once; without this each of them parsed the same file in
        # its own thread, and three parallel parses of BPIC 2019 took about
        # 1.9 GB on top of the worker, which got it killed. The others wait
        # and then read the frame the first one put in the LRU.
        with _DF_CACHE_LOCK:
            load_lock = _DF_LOAD_LOCKS.setdefault(key, threading.Lock())
        with load_lock:
            try:
                cached = self._cached_df(key)
                if cached is not None:
                    return cached
                return self._load_uncached(
                    file_path, mtime, key, mapping_key,
                    case_id_col, activity_col, timestamp_col, resource_col, cost_col,
                )
            finally:
                with _DF_CACHE_LOCK:
                    if _DF_LOAD_LOCKS.get(key) is load_lock:
                        del _DF_LOAD_LOCKS[key]

    @staticmethod
    def _cached_df(key: tuple) -> pd.DataFrame | None:
        with _DF_CACHE_LOCK:
            cached = _DF_CACHE.get(key)
            if cached is None:
                return None
            _DF_CACHE.move_to_end(key)
            return cached.copy(deep=False)

    def _load_uncached(
        self,
        file_path: str,
        mtime: float | None,
        key: tuple,
        mapping_key: tuple,
        case_id_col: str,
        activity_col: str,
        timestamp_col: str,
        resource_col: str | None,
        cost_col: str | None,
    ) -> pd.DataFrame:
        """Read the parquet sidecar or parse the source, then cache the frame."""
        # Layer 2: parquet sidecar on disk. Valid only if it is at least as new
        # as the source (an older sidecar means the source was re-uploaded under
        # the same path, so the cache is stale and we re-parse).
        sidecar = _normalized_sidecar_path(file_path, mapping_key) if mtime is not None else None
        if sidecar and os.path.exists(sidecar):
            try:
                if os.path.getmtime(sidecar) >= mtime:
                    df = read_parquet(sidecar)
                    self._remember_df(key, df)
                    return df.copy(deep=False)
            except Exception as e:  # noqa: BLE001 — corrupt/partial sidecar
                logger.warning("Ignoring unreadable parquet sidecar %s: %s", sidecar, e)

        # Cache miss on both layers — parse the source.
        df = self.ingestion_service.load_event_log(
            file_path=file_path,
            case_id_col=case_id_col,
            activity_col=activity_col,
            timestamp_col=timestamp_col,
            resource_col=resource_col,
            cost_col=cost_col,
        )

        # Persist the sidecar for next time (best-effort — a write failure just
        # means the next load re-parses). Drop sibling sidecars for stale
        # mappings/mtimes so the cache for one log can't accumulate on disk.
        if sidecar:
            try:
                # Write to a process/thread-unique temp file then atomically
                # rename, so a concurrent cold load (e.g. two worker tasks) can
                # never read a half-written parquet.
                tmp = f"{sidecar}.tmp.{os.getpid()}.{threading.get_ident()}"
                df.to_parquet(tmp, index=False)
                os.replace(tmp, sidecar)
                # Arrow keeps what the write needed (about the size of the
                # frame) unless asked to give it back.
                release_unused()
                for old in glob.glob(f"{glob.escape(file_path)}.*.norm.parquet"):
                    if old != sidecar:
                        try:
                            os.remove(old)
                        except OSError:
                            pass
            except Exception as e:  # noqa: BLE001 — parquet write can fail on exotic dtypes
                logger.warning("Could not write parquet sidecar %s: %s", sidecar, e)
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass

        if mtime is not None:
            self._remember_df(key, df)
            return df.copy(deep=False)
        return df

    @staticmethod
    def _remember_df(key: tuple, df: pd.DataFrame) -> None:
        """Insert a frame into the in-process LRU, evicting the oldest."""
        with _DF_CACHE_LOCK:
            _DF_CACHE[key] = df
            _DF_CACHE.move_to_end(key)
            while len(_DF_CACHE) > _DF_CACHE_MAX:
                _DF_CACHE.popitem(last=False)

    def run_discovery(
        self, df: pd.DataFrame, algorithm: str = "dfg", parameters: dict = None
    ) -> dict:
        """
        Run process discovery using the specified algorithm.

        Delegates to DiscoveryService.discover.
        """
        return self.discovery_service.discover(
            df=df, algorithm=algorithm, parameters=parameters
        )

    def run_conformance(
        self,
        df: pd.DataFrame,
        reference_model: dict = None,
        method: str = "token_replay",
    ) -> dict:
        """
        Run conformance checking against a reference model.

        Args:
            df: Event log DataFrame (standard column names).
            reference_model: Optional pre-discovered model. If absent, one
                is discovered from the log using the Inductive Miner.
            method: Conformance method — one of:
                - "token_replay" (default): classic Petri-net token replay
                - "alignment": optimal-alignment conformance
                  (more accurate on skipped activities / invisible
                  transitions; strictly more expensive)
                - "decomposed": accepted as a name for alignment; there
                  is no decomposed aligner (A-110)
                - "footprints": footprint-based conformance (cheapest,
                  structural-only)
                - "auto": alignment when the log is small enough to align in a
                  few seconds (see conformance.fits_inline_alignment), with an
                  INLINE_ALIGNMENT_TIME_S budget and token replay if it runs
                  out; token replay otherwise. It used to pick unbounded
                  alignment for every log under 50k events, which kept the
                  API busy for many minutes on mid-size logs (U-001, A-023).
                  The full alignment of a larger log runs as a background job
                  (app.workers.conformance_tasks).
        """
        from app.services import conformance as _conf

        if method == "auto":
            if not _conf.fits_inline_alignment(df):
                method = "token_replay"
            else:
                result = self.conformance_service.check_conformance(
                    df=df, reference_model=reference_model, method="alignment",
                    align_time_s=_conf.INLINE_ALIGNMENT_TIME_S,
                )
                if not result.get("unaligned_cases"):
                    return result
                fallback = self.conformance_service.check_conformance(
                    df=df, reference_model=reference_model, method="token_replay",
                )
                fallback["note"] = (
                    f"Alignment did not finish within {_conf.INLINE_ALIGNMENT_TIME_S} seconds, "
                    "so these are token-replay numbers. The full alignment can run in the "
                    "background from the conformance page."
                )
                return fallback

        return self.conformance_service.check_conformance(
            df=df, reference_model=reference_model, method=method,
        )

    def compute_stochastic_conformance(
        self,
        df: pd.DataFrame,
        reference_model: dict = None,
    ) -> dict:
        """Stochastic conformance via Earth Mover's Distance (EMD).

        Delegates to ConformanceService.compute_stochastic_conformance.
        See that method for the full docstring and paper references.

        Returns a dict with emd_distance, stochastic_fitness,
        top_deviating_variants, severity_breakdown, log_variants_count,
        and model_traces_sampled.
        """
        return self.conformance_service.compute_stochastic_conformance(
            df=df, reference_model=reference_model,
        )

    def run_bottleneck_analysis(
        self,
        df: pd.DataFrame,
        include_return_visits: bool = False,
        include_routine: bool = False,
        include_transfers: bool = False,
        include_endings: bool = False,
    ) -> dict:
        """
        Run bottleneck analysis to identify slow activities and transitions.

        Delegates to BottleneckService.analyze_bottlenecks.
        """
        return self.bottleneck_service.analyze_bottlenecks(
            df=df,
            include_return_visits=include_return_visits,
            include_routine=include_routine,
            include_transfers=include_transfers,
            include_endings=include_endings,
        )

    def analyze_queue(self, df: pd.DataFrame) -> dict:
        """
        Run M/M/c queue mining to estimate resource contention and wait-time
        decomposition per activity.

        Delegates to QueueMiningService.analyze (Senderovich et al., 2015).
        """
        return self.queue_mining_service.analyze(df=df)

    def run_variant_analysis(self, df: pd.DataFrame) -> dict:
        """
        Run variant analysis to identify unique process paths.

        Delegates to VariantAnalysisService.analyze_variants.
        """
        return self.variant_service.analyze_variants(df=df)

    def run_root_cause_analysis(self, df: pd.DataFrame) -> dict:
        """
        Run root cause analysis to identify attributes impacting performance.

        Delegates to RootCauseService.analyze_root_causes.
        """
        return self.root_cause_service.analyze_root_causes(df=df)

    def compute_statistics(self, df: pd.DataFrame) -> dict:
        """
        Compute comprehensive process statistics.

        Delegates to StatisticsService.compute_statistics.
        """
        return self.statistics_service.compute_statistics(df=df)

    def get_cases(self, df: pd.DataFrame, limit: int = 1000) -> dict:
        """Return summary information for each case in the event log.

        Implementation in app.services.mining.case_explorer.
        """
        return _case_explorer.get_cases(df, limit)

    def get_case_detail(self, df: pd.DataFrame, case_id: str) -> Optional[dict]:
        """Return all events for a specific case, including duration to the next

        Implementation in app.services.mining.case_explorer.
        """
        return _case_explorer.get_case_detail(df, case_id)

    def get_edge_stats(
        self,
        df: pd.DataFrame,
        source: str,
        target: str,
        bins: int = 20,
    ) -> dict:
        """Return statistics for a single (source → target) transition.

        Implementation in app.services.mining.discovery_views.
        """
        return _discovery_views.get_edge_stats(df, source, target, bins)

    def get_timeline(self, df: pd.DataFrame, limit: int = 5000, whole: bool = False) -> dict:
        """Return events sorted by timestamp for animation replay, including the

        Implementation in app.services.mining.case_explorer.
        """
        return _case_explorer.get_timeline(df, limit, whole)

    def get_dotted_chart(self, df: pd.DataFrame, limit: int = 10000) -> dict:
        """Return event data for a dotted chart visualization.

        Implementation in app.services.mining.case_explorer.
        """
        return _case_explorer.get_dotted_chart(df, limit)

    def get_social_network(self, df: pd.DataFrame) -> dict:
        """Build a handover-of-work social network between resources.

        Implementation in app.services.mining.org_mining.
        """
        return _org_mining.get_social_network(df)

    def compare_process(
        self,
        df: pd.DataFrame,
        split_attribute: str,
        split_value_a: str,
        split_value_b: str,
    ) -> dict:
        """Compare two subsets of the event log split by an attribute column.

        Implementation in app.services.mining.discovery_views.
        """
        return _discovery_views.compare_process(self, df, split_attribute, split_value_a, split_value_b)

    def get_rework(self, df: pd.DataFrame, include_routine_repeats: bool = False) -> dict:
        """Detect rework (activity repeated within the same case) and self-loops.
        Steps repeated by design are left out unless ``include_routine_repeats``.

        Implementation in app.services.mining.discovery_views.
        """
        return _discovery_views.get_rework(df, include_routine_repeats=include_routine_repeats)

    def get_activity_detail(self, df: pd.DataFrame, activity_name: str) -> dict:
        """Return detailed statistics for a single activity.

        Implementation in app.services.mining.case_explorer.
        """
        return _case_explorer.get_activity_detail(self, df, activity_name)

    def run_simulation(
        self, df: pd.DataFrame, modifications: list[dict], num_traces: int = 500
    ) -> dict:
        """Run a what-if process simulation.

        Implementation in app.services.mining.simulation.
        """
        return _simulation.run_simulation(df, modifications, num_traces)




    def generate_summary(self, df: pd.DataFrame) -> dict:
        """Generate a comprehensive process summary by running DFG discovery,

        Implementation in app.services.mining.simulation.
        """
        return _simulation.generate_summary(self, df)


    # Standard XES column names, passed as keyword arguments to the advanced endpoints
    _PM4PY_KEYS = {
        "case_id_key": "case:concept:name",
        "activity_key": "concept:name",
        "timestamp_key": "time:timestamp",
    }
    _RESOURCE_KEY = "org:resource"

    def get_performance_dfg(self, df: pd.DataFrame) -> dict:
        """Discover a performance DFG where edge weights are average transition

        Implementation in app.services.mining.discovery_views.
        """
        return _discovery_views.get_performance_dfg(df)

    def get_efg(self, df: pd.DataFrame) -> dict:
        """Discover the Eventually-Follows Graph: all pairs (a, b) where a

        Implementation in app.services.mining.discovery_views.
        """
        return _discovery_views.get_efg(df)

    def get_temporal_profile(self, df: pd.DataFrame) -> dict:
        """Discover a temporal profile (mean/stdev of time between every

        Implementation in app.services.mining.performance.
        """
        return _performance.get_temporal_profile(df)

    def get_batches(self, df: pd.DataFrame, top: int | None = None) -> dict:
        """Detect batch execution patterns (activities performed in batches by a

        Implementation in app.services.mining.performance.
        """
        return _performance.get_batches(df, top=top)

    def get_case_overlap(self, df: pd.DataFrame) -> dict:
        """Compute the number of concurrently active cases at each point in time.

        Implementation in app.services.mining.performance.
        """
        return _performance.get_case_overlap(df)

    def get_org_roles(self, df: pd.DataFrame) -> dict:
        """Discover organizational roles: groups of resources that share similar

        Implementation in app.services.mining.org_mining.
        """
        return _org_mining.get_org_roles(df)

    def get_sna(self, df: pd.DataFrame, network_type: str = "handover") -> dict:
        """Compute a Social Network Analysis matrix for the given network type.

        Implementation in app.services.mining.org_mining.
        """
        return _org_mining.get_sna(df, network_type)

    def cluster_log(self, df: pd.DataFrame, n_clusters: int = 3) -> dict:
        """Cluster the event log into n_clusters groups using KMeans on trace profiles.

        Implementation in app.services.mining.advanced_discovery.
        """
        return _advanced_discovery.cluster_log(df, n_clusters)

    def cluster_log_dbscan(self, df: pd.DataFrame, eps: float = 0.5, min_samples: int = 5) -> dict:
        """Density-based trace clustering (DBSCAN on PCA-reduced features).

        Implementation in app.services.mining.advanced_discovery.
        """
        return _advanced_discovery.cluster_log_dbscan(df, eps, min_samples)

    def run_discovery_ilp(self, df: pd.DataFrame) -> dict:
        """Discover a Petri net using ILP Miner (integer linear programming).

        Implementation in app.services.mining.advanced_discovery.
        """
        return _advanced_discovery.run_discovery_ilp(df)

    def discover_decision_rules(self, df: pd.DataFrame) -> dict:
        """Decision mining — find which case attributes predict branch choices.

        Implementation in app.services.mining.advanced_discovery.
        """
        return _advanced_discovery.discover_decision_rules(df)

    def discover_staff_assignment(self, df: pd.DataFrame) -> dict:
        """Staff assignment mining — who does what, with confidence.

        Implementation in app.services.mining.org_mining.
        """
        return _org_mining.discover_staff_assignment(df)

    def digital_twin_parameters(self, df: pd.DataFrame) -> dict:
        """Auto-discover resource-aware simulation parameters from a log.

        Implementation in app.services.mining.advanced_discovery.
        """
        return _advanced_discovery.digital_twin_parameters(df)

    def discover_dcr_rules(self, df: pd.DataFrame) -> dict:
        """Discover a minimal DCR graph (conditions + responses) from the log.

        Implementation in app.services.mining.formal_methods.
        """
        return _formal_methods.discover_dcr_rules(df)

    def check_ltl(self, df: pd.DataFrame, formula: str) -> dict:
        """Evaluate a small LTL-f dialect against every case in the log.

        Implementation in app.services.mining.formal_methods.
        """
        return _formal_methods.check_ltl(df, formula)


    def run_correlation_mining(self, df: pd.DataFrame) -> dict:
        """Correlation-miner discovery for logs without explicit case IDs.

        Implementation in app.services.mining.advanced_discovery.
        """
        return _advanced_discovery.run_correlation_mining(df)

    def get_log_skeleton(self, df: pd.DataFrame) -> dict:
        """Discover the log skeleton — six families of declarative constraints

        Implementation in app.services.mining.formal_methods.
        """
        return _formal_methods.get_log_skeleton(df)

    def get_declare(self, df: pd.DataFrame, support_threshold: float = 0.7) -> dict:
        """Discover DECLARE constraints from the event log.

        Implementation in app.services.mining.formal_methods.
        """
        return _formal_methods.get_declare(df, support_threshold)

    def check_timed_declare(self, df: pd.DataFrame, constraints: list[dict]) -> dict:
        """Evaluate SLA-aware (time-bounded) DECLARE-style constraints.

        Supports response/precedence within a time bound T plus
        existence/absence within T of the case start, with an optional
        Mon–Fri business-days duration mode. Returns per-constraint
        violation_rate, a bounded sample of violating_case_ids, and
        time-to-violation stats.

        Implementation in app.services.mining.formal_methods.
        """
        return _formal_methods.check_timed_declare(df, constraints)

    def check_four_eyes(
        self, df: pd.DataFrame, activity1: str, activity2: str
    ) -> dict:
        """Find cases that violate the four-eyes principle: cases where the same

        Implementation in app.services.mining.org_mining.
        """
        return _org_mining.check_four_eyes(df, activity1, activity2)

    def get_performance_spectrum(self, df: pd.DataFrame, limit: int = 100) -> dict:
        """Return per-case activity timelines for performance spectrum visualization.

        Implementation in app.services.mining.discovery_views.
        """
        return _discovery_views.get_performance_spectrum(df, limit)

    def get_features(self, df: pd.DataFrame) -> dict:
        """Extract a feature DataFrame from the event log (one row per case).

        Implementation in app.services.mining.advanced_discovery.
        """
        return _advanced_discovery.get_features(df)

    def generate_insights(self, df: pd.DataFrame) -> dict:
        """Run multiple analyses on the DataFrame and generate plain-language insights.

        Implementation in app.services.mining.insights.
        """
        return _insights.generate_insights(self, df)

    def detect_drifts(
        self,
        df: pd.DataFrame,
        window: str = "auto",
        sensitivity: float = 0.15,
    ) -> dict:
        """
        Detect concept drift by sliding a window over the log and computing
        Jensen-Shannon divergence between consecutive transition distributions.

        Delegates to DriftDetector.detect_drifts.

        Args:
            df:          Event log DataFrame (standard column names).
            window:      "auto", "day", "week", "month", "quarter", or "<N>cases".
            sensitivity: JSD threshold above which a transition is a drift.

        Returns:
            dict matching DriftResponse schema.
        """
        return self.drift_detector.detect_drifts(
            df=df, window=window, sensitivity=sensitivity
        )

    # ── DES delegates ──────────────────────────────────────────────────────────

    def mine_des_parameters(self, df: pd.DataFrame) -> dict:
        """
        Delegate to DESSimulator.mine_simulation_parameters.
        Extracts arrival distribution, per-activity duration stats,
        gateway probabilities, resource pools and hourly calendar.
        """
        from app.services.simulation_des import DESSimulator
        return DESSimulator().mine_simulation_parameters(df)

    def run_des_simulation(
        self,
        df: pd.DataFrame,
        scenario: dict,
        runs: int = 5,
        max_cases: int = 1000,
    ) -> dict:
        """
        Mine parameters from *df* and run DES with the given what-if scenario.
        Returns summary + baseline + delta dict as defined by DESSimulator.simulate.
        """
        from app.services.simulation_des import DESSimulator
        sim = DESSimulator()
        params = sim.mine_simulation_parameters(df)
        return sim.simulate(params, scenario, runs=runs, max_cases=max_cases)


# Module-level singleton instance
mining_engine = MiningEngine()
