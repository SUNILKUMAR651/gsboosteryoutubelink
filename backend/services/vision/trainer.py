"""Custom Teaching Board Detector Training & Annotation Dataset Pathway.

An untrained generic object detector cannot reliably distinguish classroom
whiteboards, blackboards, smart panels, and projection areas from room walls
or posters. This module provides dataset export (YOLO/COCO format) from
verified user board_roi_override annotations and a clean training manifest
generator for fine-tuning a lightweight YOLOv8/RT-DETR board detector.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List


@dataclass
class BoardAnnotationSample:
    image_path: str
    board_type: str  # whiteboard, blackboard, smart_board, slide
    bbox: Dict[str, float]  # normalized x, y, width, height


BOARD_CLASS_MAP = {
    "whiteboard": 0,
    "blackboard": 1,
    "smart_board": 2,
    "slide": 3,
}


def export_yolo_training_dataset(
    samples: List[BoardAnnotationSample],
    output_dir: Path,
) -> Path:
    """Export verified board ROI annotations in standard YOLO dataset format."""
    labels_dir = output_dir / "labels"
    labels_dir.mkdir(parents=True, exist_ok=True)

    for sample in samples:
        cls_id = BOARD_CLASS_MAP.get(sample.board_type, 0)
        cx = sample.bbox["x"] + sample.bbox["width"] / 2.0
        cy = sample.bbox["y"] + sample.bbox["height"] / 2.0
        w = sample.bbox["width"]
        h = sample.bbox["height"]
        stem = Path(sample.image_path).stem
        (labels_dir / f"{stem}.txt").write_text(f"{cls_id} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}\n", encoding="utf-8")

    dataset_yaml = output_dir / "board_dataset.yaml"
    dataset_yaml.write_text(
        json.dumps(
            {
                "path": str(output_dir.resolve()),
                "train": "images",
                "val": "images",
                "names": {v: k for k, v in BOARD_CLASS_MAP.items()},
                "note": "Fine-tune custom weights; never deploy generic COCO weights as a board detector.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return dataset_yaml
