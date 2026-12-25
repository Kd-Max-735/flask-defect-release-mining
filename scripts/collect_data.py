from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis.rq2 import DefectReleasePipeline


def main() -> None:
    pipeline = DefectReleasePipeline(ROOT)
    pipeline.collect()
    issues = pipeline.read_json(pipeline.raw / "issues_2024_2025.json")
    releases = pipeline.read_json(pipeline.raw / "releases_2024_2025.json")
    events = pipeline.release_events(releases)
    events.to_csv(pipeline.processed / "release_events.csv", index=False, encoding="utf-8-sig")
    print(f"issues={len(issues)} releases={len(releases)} nonoverlapping_events={len(events)}")


if __name__ == "__main__":
    main()
