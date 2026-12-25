import json
from pathlib import Path
import sys

import pandas as pd
from docx import Document
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis.rq2 import DefectReleasePipeline


def main() -> None:
    pipeline = DefectReleasePipeline(ROOT)
    required = [
        pipeline.raw / "issues_2024_2025.json",
        pipeline.raw / "releases_2024_2025.json",
        pipeline.raw / "provenance.json",
        pipeline.annotations / "annotator_a.csv",
        pipeline.annotations / "annotator_b.csv",
        pipeline.annotations / "consensus.csv",
        pipeline.processed / "issues_scored.csv",
        pipeline.processed / "release_events.csv",
        pipeline.processed / "release_windows.csv",
        pipeline.processed / "cohen_kappa.json",
        pipeline.processed / "rule_metrics.json",
        pipeline.processed / "release_effect.json",
        ROOT / "report" / "P2_缺陷识别与发布效应_RQ2报告.docx",
    ]
    required.extend(pipeline.figures / f"figure{i}_{name}.png" for i, name in (
        (1, "annotation_matrix"), (2, "release_pairs"), (3, "event_study"), (4, "monthly_counts")
    ))
    for path in required:
        if not path.is_file() or path.stat().st_size == 0:
            raise AssertionError(f"Missing or empty output: {path}")
    issues = pd.read_csv(pipeline.processed / "issues_scored.csv")
    assert len(issues) == 1050
    assert issues.iid.nunique() == len(issues)
    assert set(issues.defect) == {0, 1}
    sample = pd.read_csv(pipeline.annotations / "annotation_sample.csv")
    first = pd.read_csv(pipeline.annotations / "annotator_a.csv")
    second = pd.read_csv(pipeline.annotations / "annotator_b.csv")
    consensus = pd.read_csv(pipeline.annotations / "consensus.csv")
    assert len(sample) == len(first) == len(second) == len(consensus) == 120
    pipeline.validate_annotations(first, sample)
    pipeline.validate_annotations(second, sample)
    pipeline.validate_annotations(consensus, sample)
    events = pd.read_csv(pipeline.processed / "release_events.csv")
    windows = pd.read_csv(pipeline.processed / "release_windows.csv")
    assert len(events) == len(windows) == 21
    assert set(windows.defect_change) == set(windows.defects_post - windows.defects_pre)
    report = Document(ROOT / "report" / "P2_缺陷识别与发布效应_RQ2报告.docx")
    assert len(report.inline_shapes) == 4
    assert len(report.tables) >= 7
    text = "\n".join(p.text for p in report.paragraphs)
    for phrase in ("需求分析", "系统设计", "系统实现", "测试", "实验结果与分析", "Cohen’s κ", "DefectReleasePipeline"):
        assert phrase in text, phrase
    normal = report.styles["Normal"]
    assert normal.font.size.pt == 12
    assert normal.element.rPr.rFonts.get(qn("w:eastAsia")) == "宋体"
    assert report.styles["Heading 1"].font.size.pt == 16
    assert report.styles["Heading 1"].element.rPr.rFonts.get(qn("w:eastAsia")) == "黑体"
    summary = {
        "required_files": len(required),
        "issues": len(issues),
        "annotations": len(sample),
        "release_events": len(events),
        "report_paragraphs": len(report.paragraphs),
        "report_tables": len(report.tables),
        "report_figures": len(report.inline_shapes),
        "normal_font": "宋体 12pt",
        "heading1_font": "黑体 16pt",
        "status": "PASS",
    }
    path = pipeline.processed / "verification.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
