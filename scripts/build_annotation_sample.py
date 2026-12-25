from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis.rq2 import DefectReleasePipeline


def main() -> None:
    pipeline = DefectReleasePipeline(ROOT)
    issues = pipeline.read_json(pipeline.raw / "issues_2024_2025.json")
    frame = pd.DataFrame(issues)
    rng = np.random.default_rng(20261218)
    positions = rng.choice(len(frame), size=120, replace=False)
    sample = frame.iloc[positions].copy().reset_index(drop=True)
    sample.insert(0, "sample_id", np.arange(1, len(sample) + 1))
    sample.to_csv(pipeline.annotations / "annotation_sample.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(columns=["iid", "label", "reason"]).to_csv(
        pipeline.annotations / "annotation_template.csv", index=False, encoding="utf-8-sig"
    )
    blocks = []
    for row in sample.itertuples(index=False):
        description = str(row.description or "")
        if len(description) > 1800:
            description = description[:1500] + "\n[...]\n" + description[-300:]
        labels = ";".join(row.labels)
        blocks.append(
            f"=== SAMPLE {row.sample_id} ===\nIID: {row.iid}\nTITLE: {row.title}\n"
            f"LABELS: {labels}\nCREATED_AT: {row.created_at}\nDESCRIPTION:\n{description}\n"
        )
    (pipeline.annotations / "annotation_pack.txt").write_text(
        "\n".join(blocks), encoding="utf-8"
    )
    for begin, end in ((1, 60), (61, 120)):
        chunk = "\n".join(blocks[begin - 1:end])
        (pipeline.annotations / f"annotation_pack_{begin:03d}_{end:03d}.txt").write_text(
            chunk, encoding="utf-8"
        )
    print(f"sample={len(sample)} pack={pipeline.annotations / 'annotation_pack.txt'}")


if __name__ == "__main__":
    main()
