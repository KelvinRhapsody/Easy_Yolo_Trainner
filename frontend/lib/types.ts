export type Health = {
  ok: boolean;
  version: string;
  ffmpeg: boolean;
  modules: { cv2: boolean; ultralytics: boolean; onnx: boolean };
  data_dir: string;
};

export type Dataset = {
  id: string;
  name: string;
  description: string;
  val_ratio: number;
  created_at: string;
  class_count: number;
  image_count: number;
  confirmed_count: number;
  prelabeled_count: number;
};

export type LabelClass = {
  id: number;
  dataset_id: string;
  name: string;
  color: string;
  yolo_index: number;
};

export type ImageItem = {
  id: string;
  dataset_id: string;
  width: number;
  height: number;
  split: string;
  status: string;
  source: string;
  video_id: string | null;
  frame_index: number | null;
  original_name: string;
  folder_id: string | null;
  box_count: number;
  created_at: string;
  file_url: string;
};

export type ShapeKind = "rect" | "polygon" | "circle" | "line" | "point";

export type Annotation = {
  id: number;
  image_id: string;
  class_id: number;
  x_center: number;
  y_center: number;
  width: number;
  height: number;
  shape: ShapeKind;
  points: number[][];
  source: "manual" | "ai";
  confidence: number | null;
};

export type VideoJob = {
  id: string;
  dataset_id: string;
  filename: string;
  status: string;
  mode: string;
  fps: number;
  scene_threshold: number;
  max_frames: number;
  decoder: string;
  extracted: number;
  error: string;
  created_at: string;
  finished_at: string | null;
};

export type TrainRun = {
  id: string;
  dataset_id: string;
  version: number;
  status: string;
  base_model: string;
  epochs: number;
  imgsz: number;
  batch: number;
  device: string;
  patience: number;
  current_epoch: number;
  best_map50: number | null;
  metrics: Record<string, number>;
  log: string;
  class_names: string[];
  weights_ready: boolean;
  onnx_ready: boolean;
  error: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type PrelabelJob = {
  id: string;
  dataset_id: string;
  run_id: string;
  status: string;
  confidence: number;
  total: number;
  done: number;
  labeled: number;
  error: string;
  created_at: string;
  finished_at: string | null;
};

export type FolderItem = {
  id: string;
  dataset_id: string;
  name: string;
  video_id: string | null;
  archived: boolean;
  archived_at: string | null;
  image_count: number;
  confirmed_count: number;
  created_at: string;
};

export type ArchiveLogItem = {
  id: string;
  dataset_id: string;
  action: string;
  folder_name: string;
  archive_folder_id: string;
  image_count: number;
  bytes_freed: number;
  detail: string;
  created_at: string;
};

export type ShapeDraft = {
  id: string;
  class_id: number;
  shape: ShapeKind;
  points: { x: number; y: number }[];
  x: number;
  y: number;
  w: number;
  h: number;
  source: "manual" | "ai";
  confidence: number | null;
};
