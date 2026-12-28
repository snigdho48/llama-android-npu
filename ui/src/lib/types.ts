export interface SwapDevice {
  path: string;
  kind: string;
  total: number;
  used: number;
  priority: number;
}

export interface StorageInfo {
  total: number;
  free: number;
  used: number;
}

export interface ToksPoint {
  ts: number;
  gen_tps: number;
  prompt_tps?: number | null;
}

export interface MemoryInfo {
  total: number;
  available: number;
  free: number;
  used: number;
  used_percent: number;
  zram_total: number;
  zram_used: number;
  swap_devices?: SwapDevice[];
  ufs_swap_total_mb?: number;
  ufs_swap_used_mb?: number;
  ufs_swap_free_mb?: number;
  ufs_swap_active?: boolean;
  zram_total_mb?: number;
  zram_used_mb?: number;
  zram_free_mb?: number;
}

export interface TimingsInfo {
  prompt_tps: number | null;
  gen_tps: number | null;
  prompt_tokens: number | null;
  gen_tokens: number | null;
  ttft_ms?: number | null;
}

export interface HardwareDevice {
  name: string;
  desc: string;
}

export interface StatusPayload {
  loaded_model: string | null;
  loading_model: string | null;
  active_model: string | null;
  last_error: string | null;
  last_error_model: string | null;
  loading_elapsed: number | null;
  loaded_at: number | null;
  load_seconds: number | null;
  worker_pid: number | null;
  worker_rss: number | null;
  active_requests: number;
  idle_seconds: number;
  version: string;
  port: number;
  lan_ip: string | null;
  memory: MemoryInfo;
  cpu_percent: number | null;
  cpu_cores: number | null;
  soc_temp_c: number | null;
  battery_temp_c?: number | null;
  battery_percent?: number | null;
  gpu_busy_pct?: number | null;
  gpu_freq_mhz?: number | null;
  storage?: StorageInfo;
  active_downloads?: number;
  image_gen_active?: {
    running: boolean;
    model: string | null;
    started_at: number | null;
  };
  toks_series?: ToksPoint[];
  system_uptime: number | null;
  router_uptime: number;
  idle_minutes: number;
  last_timings: TimingsInfo;
  devices: HardwareDevice[];
  soc: string;
  models_count: number;
  loadavg: number | null;
}

export interface ModelItem {
  id: string;
  name?: string;
  filename: string;
  type?: "llm" | "image" | "video";
  mode?: "kontext" | "img2img";
  param_size?: string | null;
  uncensored?: boolean;
  vision?: boolean;
  mmproj?: string | null;
  description?: string;
  ready?: boolean;
  downloading?: boolean;
  missing_files?: string[];
  tasks?: string[];
  needs_image?: boolean;
  supports_image?: boolean;
  defaults?: Record<string, unknown>;
  size: number;
  quant: string;
  configured: boolean;
  device: string;
  ctx_size: string | null;
  n_gpu_layers: string | null;
  ubatch_size: string | null;
  cache_ram: string | null;
  threads: string | null;
  ram_estimate: number;
  selected?: boolean;
  resident?: boolean;
  status: "loaded" | "loading" | "unloaded";
}

export interface TelemetryPoint {
  ts: number;
  ram_pct: number;
  ram_used: number;
  ram_total: number;
  zram_used: number;
  zram_total: number;
  cpu_pct: number;
  soc_temp_c: number | null;
  gen_tps: number | null;
  active_requests: number;
}

export interface RecentRequest {
  id: number | string;
  ts: number;
  model: string;
  mode?: "text" | "image" | "video" | string;
  duration_s: number;
  ttft_ms?: number | null;
  prompt_tokens: number | null;
  gen_tokens: number | null;
  prompt_tps: number | null;
  gen_tps: number | null;
  status: number | null;
  /** processing | queued | completed | canceled | failed */
  state?: "processing" | "queued" | "completed" | "canceled" | "failed" | string;
  /** Registry id used by POST /api/cancel for live rows */
  request_id?: string | null;
  live?: boolean;
  source?: "ui" | "openai" | string;
}

export interface SessionStats {
  total_requests: number;
  total_prompt_tokens: number;
  total_gen_tokens: number;
  avg_latency_s?: number | null;
  avg_gen_tps?: number | null;
  last_ttft_ms?: number | null;
  started_at: number;
}

export interface TelemetryBundle {
  status: StatusPayload;
  models: ModelItem[];
  history: TelemetryPoint[];
  recent_requests: RecentRequest[];
  session_stats: SessionStats;
  downloads?: DownloadJob[];
}

export interface DownloadJob {
  id: string;
  repo_id: string;
  filename: string;
  basename: string;
  url: string;
  status: "downloading" | "done" | "error" | "canceled";
  downloaded: number;
  total: number;
  speed_bps: number;
  eta_s: number | null;
  error: string | null;
  started_at: number;
  updated_at: number;
}

export interface HFSearchItem {
  id: string;
  author: string;
  downloads: number;
  likes: number;
  last_modified: string;
  tags: string[];
  pipeline_tag: string;
  gated: boolean;
  private: boolean;
}

export interface HFModelFile {
  path: string;
  filename: string;
  size: number;
  ram_estimate: number;
  quant: string;
  is_mmproj: boolean;
  npu_optimal: boolean;
  sha256?: string;
  installed: boolean;
  url: string;
}

export interface HFModelDetail {
  id: string;
  author: string;
  downloads: number;
  likes: number;
  last_modified: string;
  pipeline_tag: string;
  license: string;
  gated: boolean;
  tags: string[];
  readme: string;
  files: HFModelFile[];
}

export interface ModelSettingField {
  key: string;
  label: string;
  hint: string;
  type: "select" | "number";
  options?: { value: string; label: string }[];
  min?: number;
  max?: number;
  step?: number;
}

export interface ModelSettingsResponse {
  model: string;
  media?: boolean;
  kind?: "image" | "video";
  name?: string;
  fields?: ModelSettingField[];
  settings: Record<string, string | number | null>;
  overrides: Record<string, string>;
  defaults: Record<string, string | null>;
  sources: Record<string, "model" | "global" | "builtin">;
  devices: string[];
}

export interface GeneratedImageInfo {
  url: string;
  filename: string;
  width: number;
  height: number;
  steps: number;
  seed: number;
  generationTimeS: number;
  backend: string;
  modelName?: string;
}

export interface GeneratedVideoInfo {
  url: string;
  downloadUrl: string;
  aviDownloadUrl?: string;
  poster?: string;
  filename: string;
  width: number;
  height: number;
  frames: number;
  fps: number;
  steps: number;
  seed: number;
  generationTimeS: number;
  backend: string;
  modelName?: string;
  jobId?: string;
  status?: "queued" | "running" | "converting" | "done" | "failed" | "canceled";
  progress?: { step: number; steps: number } | null;
  error?: string;
}

export interface SavedVideoFile {
  filename: string;
  url: string;
  download_url: string;
  avi_url?: string;
  poster_url?: string;
  size: number;
  created_at: number;
}

export interface GeneratedFileInfo {
  filename: string;
  title: string;
  format: string;
  size: number;
  path?: string;
  mime?: string;
  url: string;
  download_url: string;
  created_at?: number;
}

export interface WebSource {
  title: string;
  url: string;
  snippet?: string;
  content?: string;
  fetched?: boolean;
}

export interface AgentStep {
  id?: string;
  kind?: string;
  type?: string;
  tool?: string;
  name?: string;
  input?: string;
  output?: string;
  status?: string;
  content?: string;
  ts?: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  reasoning?: string;
  thinkingMs?: number;
  model?: string;
  ts: number;
  attachments?: ChatAttachment[];
  generatedImage?: GeneratedImageInfo;
  imageJob?: { id: string; status: string; progress?: { step: number; steps: number } | null; startedAt?: number | null; steps?: number } | null;
  textJob?: { id: string; status: string } | null;
  generatedVideo?: GeneratedVideoInfo;
  videoJob?: {
    id?: string;
    jobId?: string;
    model?: string;
    status: string;
    progress?: { step: number; steps: number } | null;
    error?: string;
  };
  generatedFiles?: GeneratedFileInfo[];
  webSources?: WebSource[];
  agentSteps?: AgentStep[];
  metrics?: {
    tps?: number;
    tokens?: number;
    durationS?: number;
  };
}

export interface ChatSession {
  id: string;
  title: string;
  model: string | null;
  pinned?: boolean;
  messages: ChatMessage[];
  updatedAt: number;
}

export interface ChatParams {
  systemPrompt: string;
  temperature: number;
  topP: number;
  maxTokens: number;
  thinking: "auto" | "on" | "off";
  stream: boolean;
  webSearch?: boolean;
  agentMode?: boolean;
  videoFrames?: number;
  videoSteps?: number;
  videoWidth?: number;
  videoHeight?: number;
}

export interface ChatAttachment {
  id: string;
  name: string;
  mime: string;
  size: number;
  kind: "image" | "audio" | "video" | "text" | "binary";
  dataUrl?: string;
  thumb?: string;
  text?: string;
  format?: string;
  note?: string;
}
