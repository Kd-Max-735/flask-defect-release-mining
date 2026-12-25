import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis.rq2 import DefectReleasePipeline


def main() -> None:
    pipeline = DefectReleasePipeline(ROOT)
    sample = pd.read_csv(pipeline.annotations / "annotation_sample.csv")
    for name in ("a", "b"):
        parts = [
            pd.read_csv(pipeline.annotations / f"annotator_{name}_{begin:03d}_{end:03d}.csv")
            for begin, end in ((1, 60), (61, 120))
        ]
        frame = pd.concat(parts, ignore_index=True)
        pipeline.validate_annotations(frame, sample)
        frame = sample[["iid"]].merge(frame, on="iid", how="left", validate="one_to_one")
        frame.to_csv(pipeline.annotations / f"annotator_{name}.csv", index=False, encoding="utf-8-sig")
    first = pd.read_csv(pipeline.annotations / "annotator_a.csv")
    second = pd.read_csv(pipeline.annotations / "annotator_b.csv")
    result = pipeline.cohen_kappa(first["label"].tolist(), second["label"].tolist())
    tables = pipeline.processed
    tables.mkdir(parents=True, exist_ok=True)
    (tables / "cohen_kappa_pre_adjudication.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    merged = sample[["sample_id", "iid", "title", "labels", "description"]].copy()
    merged["label_a"] = first["label"]
    merged["reason_a"] = first["reason"]
    merged["label_b"] = second["label"]
    merged["reason_b"] = second["reason"]
    disagreements = merged.loc[merged["label_a"] != merged["label_b"]].copy()
    disagreements.to_csv(pipeline.annotations / "disagreements.csv", index=False, encoding="utf-8-sig")
    blocks = []
    for row in disagreements.itertuples(index=False):
        description = str(row.description or "")
        if len(description) > 2200:
            description = description[:1800] + "\n[...]\n" + description[-400:]
        blocks.append(
            f"=== SAMPLE {row.sample_id} ===\nIID: {row.iid}\nTITLE: {row.title}\n"
            f"LABELS: {row.labels}\nDESCRIPTION:\n{description}\n"
            f"A_LABEL: {row.label_a}\nA_REASON: {row.reason_a}\n"
            f"B_LABEL: {row.label_b}\nB_REASON: {row.reason_b}\n"
        )
    (pipeline.annotations / "adjudication_pack.txt").write_text("\n".join(blocks), encoding="utf-8")
    pd.DataFrame(columns=["iid", "label", "reason"]).to_csv(
        pipeline.annotations / "adjudication.csv", index=False, encoding="utf-8-sig"
    )
    print(json.dumps(result, ensure_ascii=False))
    print(f"disagreements={len(disagreements)}")


if __name__ == "__main__":
    main()
