export type NodeId =
  | 'baseline'
  | 'proposer'
  | 'guardrails'
  | 'runner'
  | 'evaluator'
  | 'gate_accept'
  | 'gate_rollback';

export interface PasswordOptions {
  min_length: number;
  require_uppercase: boolean;
  require_lowercase: boolean;
  require_digit: boolean;
  require_special: boolean;
  disallow_spaces: boolean;
  disallow_common: boolean;
  disallow_repeats: boolean;
  require_two_specials: boolean;
  disallow_sequential: boolean;
}

export interface TaskItem {
  id: string;
  title: string;
  description: string;
  entrypoint: string;
  kind: 'builtin' | 'custom';
  baseline_code: string;
  supports_mock: boolean;
  has_options?: boolean;
  default_cycles?: number;
  test_cases?: Array<{
    case_id: string;
    tags?: string[];
    input: unknown;
    expected: unknown;
  }>;
}

export interface CaseFailure {
  case_id: string;
  tags: string[];
  input_text: string;
  expected: Record<string, unknown>;
  actual: Record<string, unknown> | null;
  case_score: number;
  error: string | null;
}

export interface EvaluationReport {
  solver_version: string;
  total_cases: number;
  cases_passed: number;
  case_pass_rate: number;
  accuracy: number;
  unit_tests_total: number;
  unit_tests_passed: number;
  unit_test_pass_rate: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  composite_score: number;
  failures: CaseFailure[];
}

export interface CycleRecord {
  cycle: number;
  proposer: string;
  base_version: string;
  proposed_version: string;
  hypothesis: string;
  rationale: string;
  target_failure_tags: string[];
  ast_check_passed: boolean;
  ast_error: string | null;
  candidate_sha256: string;
  decision: 'accepted' | 'rolled_back';
  decision_reason: string;
  before_score: number;
  after_score: number | null;
  before_accuracy: number;
  after_accuracy: number | null;
  cases_passed: string | null;
  unit_tests_passed: string | null;
  avg_latency_ms: number | null;
}

export interface CodeVersion {
  id: string;
  cycle: number;
  label: string;
  source: string;
  diff?: string;
  status: 'baseline' | 'proposed' | 'accepted' | 'rolled_back';
  hypothesis?: string;
  rationale?: string;
  report?: EvaluationReport;
  astError?: string | null;
}

export interface FoundryEvent {
  type: string;
  ts: number;
  run_id?: string;
  task?: string;
  proposer?: string;
  node_id?: NodeId;
  status?: string;
  cycle?: number;
  message?: string;
  source?: string;
  report?: EvaluationReport;
  version_label?: string;
  hypothesis?: string;
  rationale?: string;
  target_failure_tags?: string[];
  candidate_source?: string;
  diff?: string;
  ast_passed?: boolean;
  ast_error?: string | null;
  decision?: 'accepted' | 'rolled_back';
  reason?: string;
  record?: CycleRecord;
  best_source?: string;
  error?: string;
  summary?: {
    baseline_score: number;
    final_score: number;
    baseline_accuracy: number;
    final_accuracy: number;
    accepted_cycles: number;
    rolled_back_cycles: number;
    cycles_executed: number;
  };
}
