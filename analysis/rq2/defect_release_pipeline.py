from __future__ import annotations

import json
import math
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import numpy as np
import pandas as pd
from scipy import stats


class DefectReleasePipeline:
    POSITIVE_LABELS = {"bug", "type::bug", "regression"}
    NEGATIVE_LABELS = {
        "documentation",
        "feature::addition",
        "feature::enhancement",
        "support",
        "type::feature",
        "type::maintenance",
        "type::task",
    }
    STRONG_PATTERNS = re.compile(
        r"\b(bug|crash(?:es|ed|ing)?|panic|deadlock|regression|segfault|"
        r"data loss|race condition|memory leak|incorrect|unexpected|broken)\b",
        re.IGNORECASE,
    )
    WEAK_PATTERNS = re.compile(
        r"\b(error|errors|fail|fails|failed|failure|hang|hangs|wrong|fatal|"
        r"unable|corrupt|corruption|not working|does not work|doesn't work)\b",
        re.IGNORECASE,
    )

    def __init__(self, root: str | Path, project: str = "gitlab-org/gitlab-runner") -> None:
        self.root = Path(root)
        self.project = project
        self.project_id = urllib.parse.quote(project, safe="")
        self.api = f"https://gitlab.com/api/v4/projects/{self.project_id}"
        # 按仓库现有框架归档：原始缓存避开顶层 data/raw（CI 禁止入库），
        # 标注与派生结果按 RQ2 子目录存放，图表进入 figures/rq2。
        self.raw = self.root / "data" / "rq2" / "raw"
        self.processed = self.root / "data" / "processed" / "rq2"
        self.annotations = self.root / "data" / "annotations" / "rq2"
        self.figures = self.root / "figures" / "rq2"
        for directory in (self.raw, self.processed, self.annotations, self.figures):
            directory.mkdir(parents=True, exist_ok=True)

    def _get(self, endpoint: str, params: dict[str, object]) -> tuple[list[dict], dict[str, str]]:
        url = f"{self.api}/{endpoint}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "rq2-course-research/1.0"},
        )
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    return json.loads(response.read()), dict(response.headers.items())
            except Exception as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(2 ** attempt)
        raise RuntimeError(f"GitLab request failed: {url}") from last_error

    def _paginate(self, endpoint: str, params: dict[str, object]) -> list[dict]:
        records: list[dict] = []
        page = 1
        while True:
            query = dict(params)
            order_by = "created_at" if endpoint == "issues" else "released_at"
            query.update({"page": page, "per_page": 100, "order_by": order_by, "sort": "asc"})
            batch, headers = self._get(endpoint, query)
            records.extend(batch)
            headers = {key.lower(): value for key, value in headers.items()}
            next_page = headers.get("x-next-page", "")
            if not batch or not next_page:
                break
            page = int(next_page)
        return records

    def collect(self, start: str = "2024-01-01", end: str = "2026-01-01") -> None:
        issue_params = {
            "created_after": f"{start}T00:00:00Z",
            "created_before": f"{end}T00:00:00Z",
            "with_labels_details": "false",
        }
        issues = self._paginate("issues", issue_params)
        issue_fields = [
            "iid", "title", "description", "labels", "state", "created_at",
            "updated_at", "closed_at", "web_url", "confidential", "issue_type",
        ]
        clean_issues = [
            {key: issue.get(key) for key in issue_fields}
            for issue in issues
            if not issue.get("confidential", False) and issue.get("issue_type", "issue") == "issue"
        ]
        releases = self._paginate(
            "releases",
            {"released_after": f"{start}T00:00:00Z", "released_before": f"{end}T00:00:00Z"},
        )
        release_fields = ["tag_name", "name", "description", "released_at", "web_url"]
        clean_releases = [{key: release.get(key) for key in release_fields} for release in releases]
        self._write_json(self.raw / "issues_2024_2025.json", clean_issues)
        self._write_json(self.raw / "releases_2024_2025.json", clean_releases)
        self._write_json(
            self.raw / "provenance.json",
            {
                "project": self.project,
                "api": self.api,
                "created_after": issue_params["created_after"],
                "created_before": issue_params["created_before"],
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "issue_count": len(clean_issues),
                "release_count": len(clean_releases),
                "selection": "Public non-confidential issues of type ISSUE; all releases in interval",
            },
        )

    @staticmethod
    def _write_json(path: Path, value: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    @staticmethod
    def read_json(path: str | Path) -> list[dict]:
        return json.loads(Path(path).read_text(encoding="utf-8"))

    @classmethod
    def rule_label(cls, issue: dict) -> int:
        labels = {str(label).strip().lower() for label in issue.get("labels") or []}
        if labels & cls.POSITIVE_LABELS or any(label.startswith("bug::") for label in labels):
            return 1
        text = f"{issue.get('title') or ''}\n{issue.get('description') or ''}"
        strong = len(cls.STRONG_PATTERNS.findall(text))
        weak = len(cls.WEAK_PATTERNS.findall(text))
        score = min(strong, 3) * 2 + min(weak, 3)
        if labels & cls.NEGATIVE_LABELS:
            score -= 4
        return int(score >= 3)

    @staticmethod
    def stable_release(release: dict) -> bool:
        tag = str(release.get("tag_name") or "")
        return bool(re.fullmatch(r"v?\d+\.\d+\.\d+", tag, flags=re.IGNORECASE))

    @classmethod
    def release_events(
        cls,
        releases: Sequence[dict],
        start: str = "2024-01-01",
        end: str = "2026-01-01",
        window: int = 14,
    ) -> pd.DataFrame:
        first = pd.Timestamp(start, tz="UTC") + pd.Timedelta(days=window)
        last = pd.Timestamp(end, tz="UTC") - pd.Timedelta(days=window)
        grouped: dict[pd.Timestamp, list[str]] = {}
        for release in releases:
            if not cls.stable_release(release):
                continue
            timestamp = pd.Timestamp(release["released_at"])
            if timestamp.tzinfo is None:
                timestamp = timestamp.tz_localize("UTC")
            else:
                timestamp = timestamp.tz_convert("UTC")
            day = timestamp.normalize()
            if first <= day < last:
                grouped.setdefault(day, []).append(release["tag_name"])
        selected: list[dict] = []
        for day in sorted(grouped):
            if selected and (day - selected[-1]["release_day"]).days < 2 * window:
                continue
            selected.append(
                {
                    "event_id": len(selected) + 1,
                    "release_day": day,
                    "tags": ";".join(sorted(grouped[day])),
                    "window_days": window,
                }
            )
        return pd.DataFrame(selected)

    @staticmethod
    def cohen_kappa(first: Sequence[int], second: Sequence[int]) -> dict[str, float | int]:
        if len(first) != len(second) or len(first) == 0:
            raise ValueError("Annotation sequences must be non-empty and have equal lengths")
        n = len(first)
        observed = sum(a == b for a, b in zip(first, second)) / n
        first_counts = Counter(first)
        second_counts = Counter(second)
        expected = sum(first_counts[k] * second_counts[k] for k in (0, 1)) / (n * n)
        kappa = float("nan") if math.isclose(expected, 1.0) else (observed - expected) / (1 - expected)
        se = math.sqrt(max(observed * (1 - observed), 0) / n) / max(1 - expected, 1e-12)
        return {
            "n": n,
            "observed_agreement": observed,
            "expected_agreement": expected,
            "kappa": kappa,
            "ci_low": kappa - 1.96 * se,
            "ci_high": kappa + 1.96 * se,
            "both_defect": sum(a == 1 and b == 1 for a, b in zip(first, second)),
            "first_only": sum(a == 1 and b == 0 for a, b in zip(first, second)),
            "second_only": sum(a == 0 and b == 1 for a, b in zip(first, second)),
            "both_non_defect": sum(a == 0 and b == 0 for a, b in zip(first, second)),
        }

    @staticmethod
    def binary_metrics(gold: Sequence[int], predicted: Sequence[int]) -> dict[str, float | int]:
        if len(gold) != len(predicted) or len(gold) == 0:
            raise ValueError("Metric sequences must be non-empty and have equal lengths")
        tp = sum(g == 1 and p == 1 for g, p in zip(gold, predicted))
        tn = sum(g == 0 and p == 0 for g, p in zip(gold, predicted))
        fp = sum(g == 0 and p == 1 for g, p in zip(gold, predicted))
        fn = sum(g == 1 and p == 0 for g, p in zip(gold, predicted))
        precision = tp / (tp + fp) if tp + fp else float("nan")
        recall = tp / (tp + fn) if tp + fn else float("nan")
        return {
            "tp": tp,
            "tn": tn,
            "fp": fp,
            "fn": fn,
            "accuracy": (tp + tn) / len(gold),
            "precision": precision,
            "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        }

    @staticmethod
    def build_windows(events: pd.DataFrame, issues: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        created = pd.to_datetime(issues["created_at"], utc=True)
        rows: list[dict] = []
        daily_rows: list[dict] = []
        for event in events.itertuples(index=False):
            day = pd.Timestamp(event.release_day)
            width = int(event.window_days)
            for period, begin, finish in (
                ("pre", day - pd.Timedelta(days=width), day),
                ("post", day, day + pd.Timedelta(days=width)),
            ):
                mask = (created >= begin) & (created < finish)
                subset = issues.loc[mask]
                rows.append(
                    {
                        "event_id": event.event_id,
                        "release_day": day,
                        "tags": event.tags,
                        "period": period,
                        "window_days": width,
                        "issues": len(subset),
                        "defects": int(subset["defect"].sum()),
                        "defect_rate": float(subset["defect"].mean()) if len(subset) else np.nan,
                    }
                )
            for offset in range(-width, width):
                begin = day + pd.Timedelta(days=offset)
                mask = (created >= begin) & (created < begin + pd.Timedelta(days=1))
                subset = issues.loc[mask]
                daily_rows.append(
                    {
                        "event_id": event.event_id,
                        "offset": offset,
                        "issues": len(subset),
                        "defects": int(subset["defect"].sum()),
                    }
                )
        wide = pd.DataFrame(rows).pivot(
            index=["event_id", "release_day", "tags", "window_days"], columns="period"
        )
        wide.columns = [f"{metric}_{period}" for metric, period in wide.columns]
        wide = wide.reset_index()
        wide["defect_change"] = wide["defects_post"] - wide["defects_pre"]
        wide["issue_change"] = wide["issues_post"] - wide["issues_pre"]
        return wide, pd.DataFrame(daily_rows)

    @staticmethod
    def release_effect(windows: pd.DataFrame) -> dict[str, float | int]:
        pre = windows["defects_pre"].astype(int).to_numpy()
        post = windows["defects_post"].astype(int).to_numpy()
        difference = post - pre
        n_pre = int(pre.sum())
        n_post = int(post.sum())
        total = n_pre + n_post
        binomial = stats.binomtest(n_post, total, 0.5) if total else None
        if total:
            low_p = 0.0 if n_post == 0 else stats.beta.ppf(0.025, n_post, total - n_post + 1)
            high_p = 1.0 if n_post == total else stats.beta.ppf(0.975, n_post + 1, total - n_post)
            ratio = n_post / n_pre if n_pre else float("inf")
            low_ratio = low_p / (1 - low_p) if low_p < 1 else float("inf")
            high_ratio = high_p / (1 - high_p) if high_p < 1 else float("inf")
        else:
            ratio = low_ratio = high_ratio = float("nan")
        nonzero = difference != 0
        wilcoxon = stats.wilcoxon(post, pre, zero_method="wilcox") if nonzero.any() else None
        t_test = stats.ttest_rel(post, pre) if len(pre) > 1 else None
        return {
            "events": len(windows),
            "defects_pre": n_pre,
            "defects_post": n_post,
            "mean_pre": float(pre.mean()),
            "mean_post": float(post.mean()),
            "median_change": float(np.median(difference)),
            "increased_events": int((difference > 0).sum()),
            "decreased_events": int((difference < 0).sum()),
            "unchanged_events": int((difference == 0).sum()),
            "rate_ratio": ratio,
            "rate_ratio_ci_low": low_ratio,
            "rate_ratio_ci_high": high_ratio,
            "pooled_p": float(binomial.pvalue) if binomial else float("nan"),
            "wilcoxon_statistic": float(wilcoxon.statistic) if wilcoxon else 0.0,
            "wilcoxon_p": float(wilcoxon.pvalue) if wilcoxon else float("nan"),
            "paired_t_statistic": float(t_test.statistic) if t_test else float("nan"),
            "paired_t_p": float(t_test.pvalue) if t_test else float("nan"),
        }

    @staticmethod
    def validate_annotations(frame: pd.DataFrame, sample: pd.DataFrame) -> None:
        required = {"iid", "label", "reason"}
        if not required.issubset(frame.columns):
            raise ValueError(f"Annotation file must contain {sorted(required)}")
        if frame["iid"].duplicated().any() or set(frame["iid"]) != set(sample["iid"]):
            raise ValueError("Annotation IIDs must exactly match the sample without duplicates")
        if not set(frame["label"]).issubset({0, 1}):
            raise ValueError("Annotation labels must be binary 0/1")
        if frame["reason"].fillna("").str.strip().eq("").any():
            raise ValueError("Every annotation requires a reason")
