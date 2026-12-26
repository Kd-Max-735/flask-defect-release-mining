"""评估 Flask 共享 is_bug 规则的可复核一致性诊断。

读取 ``data/processed/issues.csv``，把带标签子集的 label 与标题关键词相比较，
输出 JSON 与一行 CSV。不采网络、不改缺陷表、不伪造人工标注。
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from analysis.rq2_defect_audit import diagnose_flask_rule  # noqa: E402
from scripts.config import PROCESSED, bootstrap  # noqa: E402


def run() -> dict[str, object]:
    issues_path = PROCESSED / "issues.csv"
    if not issues_path.exists():
        raise SystemExit("缺少 data/processed/issues.csv")
    issues = pd.read_csv(issues_path, encoding="utf-8-sig")
    result = diagnose_flask_rule(issues)
    result["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result["generator"] = "python -m scripts.evaluate_defect_rule"
    result["input"] = {
        "path": "data/processed/issues.csv",
        "sha256": hashlib.sha256(issues_path.read_bytes()).hexdigest(),
        "rows": int(len(issues)),
    }
    json_path = PROCESSED / "rq2_rule_diagnostic.json"
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    row = result["labeled_vs_keyword"]
    table = pd.DataFrame(
        [
            {
                "reference": row["reference"],
                "prediction": row["prediction"],
                "n": row["n"],
                **{
                    key: row[key]
                    for key in (
                        "tp", "tn", "fp", "fn", "accuracy", "precision", "recall",
                        "specificity", "f1", "observed_agreement", "expected_agreement", "kappa",
                    )
                },
            }
        ]
    )
    table.to_csv(
        PROCESSED / "rq2_rule_diagnostic.csv",
        index=False,
        encoding="utf-8",
        lineterminator="\n",
        float_format="%.10f",
    )
    return result


def main() -> int:
    bootstrap()
    result = run()
    overall = result["overall"]
    agreement = result["labeled_vs_keyword"]
    print(
        f"Flask issue={overall['issue_count']}，标签覆盖={overall['label_coverage']:.2%}；"
        f"有标签 n={agreement['n']}：acc={agreement['accuracy']:.4f}，"
        f"precision={agreement['precision']:.4f}，recall={agreement['recall']:.4f}，"
        f"F1={agreement['f1']:.4f}，κ={agreement['kappa']:.4f}（标签 vs 关键词，非人工金标准）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
