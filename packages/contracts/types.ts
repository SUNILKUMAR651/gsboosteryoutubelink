export type ExtractionMode =
  | "board_exact"
  | "smart_board_notes"
  | "complete_lecture"
  | "original_snapshots";

export type BlockType =
  | "heading"
  | "paragraph"
  | "question"
  | "equation"
  | "solution_step"
  | "table"
  | "diagram"
  | "annotation"
  | "code"
  | "correction"
  | "unknown";

export type BoardEventType =
  | "TEXT_ADDED"
  | "TEXT_UPDATED"
  | "TEXT_ERASED"
  | "EQUATION_ADDED"
  | "DIAGRAM_ADDED"
  | "SLIDE_CHANGED"
  | "BOARD_CLEARED"
  | "OCCLUSION_DETECTED"
  | "CORRECTION_DETECTED";

export type PdfTemplateType =
  | "single_column"
  | "two_column"
  | "original_snapshot"
  | "math_focused"
  | "academic_notes"
  | "compact_revision"
  | "hybrid_verification";

export type PdfPageSize = "A4_PORTRAIT" | "A4_LANDSCAPE" | "LETTER";

export type UserRole =
  | "guest"
  | "free_user"
  | "paid_user"
  | "institute_member"
  | "support_agent"
  | "admin"
  | "super_admin";

export type JobStatus =
  | "queued"
  | "validating"
  | "preparing"
  | "detecting_board"
  | "extracting_frames"
  | "recognizing_content"
  | "reconstructing_math"
  | "extracting_diagrams"
  | "verifying_content"
  | "organizing_notes"
  | "generating_pdf"
  | "completed"
  | "failed"
  | "cancelled"
  | "paused_credit_limit";

export interface BoundingBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface UncertainRegion {
  text: string;
  reason: string;
  bounding_box?: BoundingBox;
}

export interface ExtractedBlockDTO {
  block_id: string;
  block_type: BlockType;
  original_text: string;
  latex: string | null;
  language: string;
  timestamp_start: number;
  timestamp_end: number;
  bounding_box: BoundingBox;
  reading_order: number;
  confidence: number;
  source_frame_id: string;
  source_image_reference: string;
  uncertain_regions: UncertainRegion[];
  previous_block_reference: string | null;
  source_channel?: "board" | "audio_transcript";
  svg_markup?: string | null;
  math_warning?: string | null;
  verified_by_user?: boolean;
}

export interface JobProgressEvent {
  job_id: string;
  status: JobStatus;
  stage_label: string;
  progress_pct: number;
  processed_duration_sec: number;
  total_duration_sec: number;
  extracted_frame_count: number;
  detected_block_count: number;
  detected_equation_count: number;
  completed_chunks: number;
  total_chunks: number;
  elapsed_sec: number;
  estimated_cost_inr: number;
  error_message?: string | null;
}
