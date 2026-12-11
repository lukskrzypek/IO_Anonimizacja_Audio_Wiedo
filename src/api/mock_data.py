from .schemas import Detection, FileReport, StreamStatusResponse

MOCK_DETECTIONS: dict[str, list[Detection]] = {
    "job_001": [
        Detection(
            id="det_0001",
            type="face",
            start_ms=12000,
            end_ms=15400,
            bbox=[0.31, 0.22, 0.08, 0.12],
            track_id=3,
            confidence=0.94,
            label=None,
            status="auto",
        ),
        Detection(
            id="det_0002",
            type="plate",
            start_ms=18500,
            end_ms=22100,
            bbox=[0.55, 0.68, 0.14, 0.06],
            track_id=7,
            confidence=0.89,
            label=None,
            status="approved",
        ),
        Detection(
            id="det_0003",
            type="text",
            start_ms=34000,
            end_ms=39000,
            bbox=[0.12, 0.78, 0.35, 0.09],
            track_id=11,
            confidence=0.81,
            label="name",
            status="auto",
        ),
        Detection(
            id="det_0004",
            type="speech_pii",
            start_ms=42100,
            end_ms=44800,
            bbox=None,
            track_id=None,
            confidence=0.91,
            label="pesel",
            status="approved",
        ),
    ]
}

MOCK_REPORT = FileReport(
    file="reportaz_01.mp4",
    faces=4,
    plates=2,
    text=3,
    speech=5,
    anonymized_total=14,
)

MOCK_STREAM_STATUS = StreamStatusResponse(
    status="running",
    latency_ms=8200,
    fps=24.0,
    detections_total=17,
    error=None,
)
