"""
Root cause analysis service.
Identifies case attributes, and the resources that worked on a case, that go
with longer or shorter case durations: a group comparison with a
Mann-Whitney U test for categorical attributes and resources, and Pearson
correlation for numerical attributes. Duration is the only outcome.
"""

import logging

import numpy as np
import pandas as pd
from scipy import stats

from app.services.pm import encoding as _enc
from app.services.pm.exactstats import mann_whitney_p

logger = logging.getLogger(__name__)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"
RESOURCE_COL = "org:resource"
COST_COL = "cost:total"

# Standard columns that should not be treated as case attributes for root cause
STANDARD_COLS = {
    CASE_COL,
    ACTIVITY_COL,
    TIMESTAMP_COL,
    RESOURCE_COL,
    COST_COL,
}

# Minimum number of cases with an attribute value to include it in the analysis
MIN_SAMPLE_SIZE = 5

# Resources compared, the ones on the most cases first.
MAX_RESOURCES = 50


class _Ranks:
    """Mann-Whitney U tests of many subsets of one sample against the rest.

    ``stats.mannwhitneyu(x[mask], x[~mask])`` ranks all of ``x`` on every
    call: a sort of every case duration per resource or attribute value.
    The ranks and the tie correction depend only on ``x``, so they are
    worked out once here, and a test is then one sum of ranks. The steps
    and their order are scipy's (``scipy/stats/_mannwhitneyu.py``, the
    asymptotic method with continuity correction), and a sum of ranks is
    exact in floating point, so the p-value is the same number.

    ``p_value`` returns None when scipy would take another route (NaNs,
    an empty side, or its exact method for a small side without ties);
    the caller then uses ``exactstats.mann_whitney_p``.
    """

    def __init__(self, values: np.ndarray):
        self._x = np.asarray(values, dtype=float)
        self._ranks = None
        self._usable = len(self._x) > 1 and not bool(np.isnan(self._x).any())

    def _prepare(self):
        x = self._x
        self._ranks = stats.rankdata(x, method="average")
        # Tie counts laid out as scipy's _rankdata returns them: each count
        # at the first position of its run in sorted order, 0 elsewhere.
        y = np.sort(x)
        first = np.concatenate([[True], y[:-1] != y[1:]])
        t = np.zeros(len(x), dtype=float)
        t[first] = np.diff(np.flatnonzero(first), append=len(x))
        self._ties = bool((t > 1).any())
        self._tie_term = (t**3 - t).sum(axis=-1)

    def p_value(self, mask: np.ndarray) -> float | None:
        if not self._usable or mask is None or len(mask) != len(self._x):
            return None
        if self._ranks is None:
            self._prepare()
        n1 = int(mask.sum())
        n2 = len(self._x) - n1
        if n1 == 0 or n2 == 0:
            return None
        if not (n1 > 8 and n2 > 8) and not self._ties:
            return None  # scipy's exact method
        r1 = self._ranks[mask].sum(axis=-1)
        u1 = r1 - n1 * (n1 + 1) / 2
        u2 = n1 * n2 - u1
        u = np.maximum(u1, u2)
        mu = n1 * n2 / 2
        n = n1 + n2
        s = np.sqrt(n1 * n2 / 12 * ((n + 1) - self._tie_term / (n * (n - 1))))
        numerator = u - mu
        numerator -= 0.5
        with np.errstate(divide="ignore", invalid="ignore"):
            z = numerator / s
        p = stats.norm.sf(z)
        p *= 2
        return np.clip(p, 0, 1)


class RootCauseService:
    """Service for root cause analysis of process performance differences."""

    def analyze_root_causes(self, df: pd.DataFrame) -> dict:
        """
        Identify case-level attributes that correlate with or impact case duration.

        For categorical attributes: compare avg case duration across different values.
        For numerical attributes: compute Pearson correlation with case duration.

        Returns:
            dict with:
                - factors: list of RootCauseFactor-compatible dicts
                - correlations: list of Correlation-compatible dicts
        """
        if df.empty:
            return {"factors": [], "correlations": []}
        # One encoding of the case column for every group-by below.
        with _enc.shared(df):
            return self._analyze_root_causes(df)

    def _analyze_root_causes(self, df: pd.DataFrame) -> dict:
        try:
            # Compute case-level duration
            case_durations = self._compute_case_durations(df)
            if case_durations.empty:
                return {"factors": [], "correlations": []}

            # Build a case-level attribute DataFrame (maybe only the duration)
            case_attributes = self._build_case_attributes(df, case_durations)

            overall_avg_duration = float(case_attributes["_case_duration"].mean())

            # Identify attribute columns (everything except _case_duration)
            attribute_cols = [
                c for c in case_attributes.columns if c != "_case_duration"
            ]

            factors = []
            correlations = []

            for col in attribute_cols:
                series = case_attributes[col].dropna()
                if series.empty:
                    continue

                if self._is_categorical(series):
                    col_factors = self._analyze_categorical(
                        case_attributes, col, overall_avg_duration
                    )
                    factors.extend(col_factors)
                elif self._is_numerical(series):
                    correlation = self._analyze_numerical(case_attributes, col)
                    if correlation is not None:
                        correlations.append(correlation)

            # The resource changes within a case, so it is not a case
            # attribute; compare the cases each resource worked on with the
            # rest (A-315: the page promised resources and got none).
            factors.extend(self._analyze_resources(df, case_durations, overall_avg_duration))

            # Sort factors by absolute impact (difference between affected and normal)
            factors.sort(
                key=lambda f: abs(f["avg_duration_affected"] - f["avg_duration_normal"]),
                reverse=True,
            )

            # Sort correlations by absolute correlation value
            correlations.sort(
                key=lambda c: abs(c["correlation_value"]),
                reverse=True,
            )

            return {"factors": factors, "correlations": correlations}

        except Exception as e:
            logger.error(f"Error in root cause analysis: {e}", exc_info=True)
            raise

    def _compute_case_durations(self, df: pd.DataFrame) -> pd.Series:
        """
        Compute total duration per case (max timestamp - min timestamp).

        Returns:
            pd.Series indexed by case_id with duration in seconds.
        """
        case_times = _enc.case_span(df, CASE_COL, TIMESTAMP_COL)
        durations = (case_times["max"] - case_times["min"]).dt.total_seconds()
        durations.name = "_case_duration"
        return durations

    def _build_case_attributes(
        self, df: pd.DataFrame, case_durations: pd.Series
    ) -> pd.DataFrame:
        """
        Build a DataFrame where each row is a case and columns are case-level
        attributes plus the duration.

        Case-level attributes are columns whose values are constant within a case
        or which represent additional metadata. We take the first value per case
        for each non-standard column.
        """
        # Identify candidate attribute columns
        candidate_cols = [c for c in df.columns if c not in STANDARD_COLS]
        if not candidate_cols:
            # Return just durations
            return case_durations.to_frame()

        # For each case, take the first value of each attribute
        # (event-level attributes like resource are excluded from STANDARD_COLS
        # only if they aren't mapped; if they are, they're in STANDARD_COLS)
        by_case, plain = _enc.groupby(df, CASE_COL)
        case_attrs = plain(by_case[candidate_cols].first())

        # Filter to columns that are truly case-level (constant within a case)
        # by checking nunique per case. A column is case-level if max nunique <= 1.
        # For efficiency with large datasets, we sample.
        case_level_cols = []
        for col in candidate_cols:
            nunique_per_case = by_case[col].nunique()
            # If 90%+ of cases have unique value for this column, treat it as case-level
            if (nunique_per_case <= 1).mean() >= 0.9:
                case_level_cols.append(col)

        if not case_level_cols:
            return case_durations.to_frame()

        case_attrs = case_attrs[case_level_cols]
        case_attrs = case_attrs.join(case_durations)

        return case_attrs

    def _is_categorical(self, series: pd.Series) -> bool:
        """Check if a series should be treated as categorical."""
        if series.dtype == object or series.dtype.name == "category":
            return True
        if series.dtype == bool:
            return True
        # Treat integers with few unique values as categorical
        if pd.api.types.is_integer_dtype(series) and series.nunique() <= 20:
            return True
        return False

    def _is_numerical(self, series: pd.Series) -> bool:
        """Check if a series should be treated as numerical."""
        if pd.api.types.is_numeric_dtype(series) and series.nunique() > 20:
            return True
        if pd.api.types.is_float_dtype(series):
            return True
        return False

    def _analyze_categorical(
        self,
        case_attrs: pd.DataFrame,
        col: str,
        overall_avg_duration: float,
    ) -> list:
        """
        For a categorical attribute, compare avg case duration across different values.

        Returns:
            list of RootCauseFactor-compatible dicts.
        """
        factors = []

        value_counts = case_attrs[col].value_counts()
        ranks = _Ranks(case_attrs["_case_duration"].to_numpy())

        for value, count in value_counts.items():
            if count < MIN_SAMPLE_SIZE:
                continue

            # Cases with this attribute value
            affected_mask = case_attrs[col] == value
            affected_durations = case_attrs.loc[affected_mask, "_case_duration"]
            normal_durations = case_attrs.loc[~affected_mask, "_case_duration"]

            if affected_durations.empty or normal_durations.empty:
                continue

            avg_affected = float(affected_durations.mean())
            avg_normal = float(normal_durations.mean())

            # Determine impact direction
            diff = avg_affected - avg_normal
            diff_ratio = abs(diff) / overall_avg_duration if overall_avg_duration > 0 else 0

            if diff > 0:
                impact = "negative"  # longer duration = negative impact on performance
            elif diff < 0:
                impact = "positive"  # shorter duration = positive impact on performance
            else:
                impact = "neutral"

            factors.append(
                {
                    "attribute": str(col),
                    "value": str(value),
                    "impact": impact,
                    "avg_duration_affected": round(avg_affected, 2),
                    "avg_duration_normal": round(avg_normal, 2),
                    "case_count": int(count),
                    "p_value": self._mann_whitney_p(
                        affected_durations, normal_durations, ranks, affected_mask.to_numpy()
                    ),
                }
            )

        return factors

    @staticmethod
    def _mann_whitney_p(affected: pd.Series, normal: pd.Series, ranks: "_Ranks | None" = None, mask=None) -> float | None:
        """Two-sided Mann-Whitney U p-value: could the two groups' durations
        come from the same distribution?"""
        p = ranks.p_value(mask) if ranks is not None else None
        if p is None:
            try:
                p = mann_whitney_p(affected.to_numpy(), normal.to_numpy())
            except ValueError:
                return None
        return round(float(p), 6) if np.isfinite(p) else None

    @staticmethod
    def _cases_by_resource(df: pd.DataFrame, case_durations: pd.Series):
        """Which cases each resource worked on, from integer codes.

        Returns ``(sizes, cases_of)``: the number of cases per resource as
        a Series indexed by resource in sorted order (what
        ``groupby(resource)`` gives), and a function from a resource to the
        boolean mask of its cases over ``case_durations``. None unless the
        case column is plain str, the resources are str or missing, and
        ``case_durations`` is indexed by the sorted case ids; the caller
        then groups the strings, which is seconds on a big log.
        """
        cc = _enc.column_codes(df, CASE_COL)
        if cc is None or len(cc) != len(case_durations):
            return None
        resources = df[RESOURCE_COL]
        if resources.dtype != object or pd.api.types.infer_dtype(resources, skipna=True) != "string":
            return None
        if not case_durations.index.equals(pd.Index(cc.sorted_uniques)):
            return None
        codes, values = pd.factorize(resources.to_numpy(), sort=True)  # -1: no resource
        worked = codes >= 0
        n_cases = len(cc)
        # Distinct (resource, case) pairs, resources ascending, then cases.
        pairs = np.unique(codes[worked].astype(np.int64) * n_cases + cc.sorted_codes[worked])
        counts = np.bincount(pairs // n_cases, minlength=len(values))
        ends = np.cumsum(counts)
        sizes = pd.Series(counts.astype(np.int64), index=pd.Index(values, name=RESOURCE_COL))
        position = {r: i for i, r in enumerate(values.tolist())}

        def cases_of(resource) -> np.ndarray:
            i = position[resource]
            mask = np.zeros(n_cases, dtype=bool)
            mask[pairs[ends[i] - counts[i]:ends[i]] % n_cases] = True
            return mask

        return sizes, cases_of

    def _analyze_resources(
        self, df: pd.DataFrame, case_durations: pd.Series, overall_avg_duration: float
    ) -> list:
        """One factor per resource: cases it worked on against the rest."""
        if RESOURCE_COL not in df.columns:
            return []
        n_cases = len(case_durations)
        coded = self._cases_by_resource(df, case_durations)
        if coded is not None:
            sizes, cases_of = coded
            if not len(sizes):
                return []
        else:
            pairs = df[[CASE_COL, RESOURCE_COL]].dropna().drop_duplicates()
            if pairs.empty:
                return []
            by_resource = pairs.groupby(RESOURCE_COL)[CASE_COL].agg(list)
            sizes = by_resource.map(len)

            def cases_of(resource):
                return case_durations.index.isin(by_resource[resource])

        sizes = sizes[sizes.between(MIN_SAMPLE_SIZE, n_cases - 1)]
        top = sizes.sort_values(ascending=False).index[:MAX_RESOURCES]
        ranks = _Ranks(case_durations.to_numpy())
        # The same durations without the case ids: a boolean pick then
        # copies no index of a million strings, twice per resource.
        durations = pd.Series(case_durations.to_numpy())
        factors = []
        for resource in top:
            mask = np.asarray(cases_of(resource))
            affected = durations[mask]
            normal = durations[~mask]
            if affected.empty or normal.empty:
                continue
            avg_affected, avg_normal = float(affected.mean()), float(normal.mean())
            diff = avg_affected - avg_normal
            factors.append({
                "attribute": RESOURCE_COL,
                "value": str(resource),
                "impact": "negative" if diff > 0 else "positive" if diff < 0 else "neutral",
                "avg_duration_affected": round(avg_affected, 2),
                "avg_duration_normal": round(avg_normal, 2),
                "case_count": int(mask.sum()),
                "p_value": self._mann_whitney_p(affected, normal, ranks, np.asarray(mask)),
            })
        return factors

    def _analyze_numerical(
        self, case_attrs: pd.DataFrame, col: str
    ) -> dict | None:
        """
        For a numerical attribute, compute Pearson correlation with case duration.

        Returns:
            Correlation-compatible dict, or None if not enough data.
        """
        valid = case_attrs[[col, "_case_duration"]].dropna()
        if len(valid) < MIN_SAMPLE_SIZE:
            return None

        # Check for zero variance
        if valid[col].std() == 0 or valid["_case_duration"].std() == 0:
            return None

        try:
            corr_value, p_value = stats.pearsonr(
                valid[col].values, valid["_case_duration"].values
            )
        except Exception as e:
            logger.warning(f"Could not compute correlation for {col}: {e}")
            return None

        return {
            "attribute": str(col),
            "correlation_value": round(float(corr_value), 4),
            "p_value": round(float(p_value), 6),
        }
