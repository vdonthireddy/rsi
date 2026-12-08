import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Flame,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Settings2,
  SkipForward,
  Square,
} from 'lucide-react';
import { CodeInspector } from './components/CodeInspector';
import { CustomTaskModal } from './components/CustomTaskModal';
import { PipelineGraph } from './components/PipelineGraph';
import { TestTelemetry } from './components/TestTelemetry';
import type {
  CodeVersion,
  CycleRecord,
  EvaluationReport,
  FoundryEvent,
  NodeId,
  PasswordOptions,
  TaskItem,
} from './types';

const DEFAULT_PASSWORD_OPTIONS: PasswordOptions = {
  min_length: 8,
  require_uppercase: true,
  require_lowercase: true,
  require_digit: true,
  require_special: true,
  disallow_spaces: true,
  disallow_common: true,
  disallow_repeats: true,
  require_two_specials: false,
  disallow_sequential: false,
};

export default function App() {
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<string>('password_validator');
  const [backend, setBackend] = useState<'mock' | 'llm'>('mock');
  const [maxCycles, setMaxCycles] = useState<number>(20);
  const [stepDelayMs, setStepDelayMs] = useState<number>(450);
  const [passwordOptions, setPasswordOptions] = useState<PasswordOptions>(DEFAULT_PASSWORD_OPTIONS);

  const [showLlmConfig, setShowLlmConfig] = useState(false);
  const [llmApiKey, setLlmApiKey] = useState('');
  const [llmBaseUrl, setLlmBaseUrl] = useState('http://127.0.0.1:11434/v1');
  const [llmModel, setLlmModel] = useState('qwen3.8');

  const [customModalOpen, setCustomModalOpen] = useState(false);

  // Live run state
  const [runId, setRunId] = useState<string | null>(null);
  const [runStatus, setRunStatus] = useState<string>('idle');
  const [activeNode, setActiveNode] = useState<NodeId | null>(null);
  const [selectedNode, setSelectedNode] = useState<NodeId>('baseline');
  const [cycle, setCycle] = useState<number>(0);
  const [lastMessage, setLastMessage] = useState<string>('');
  const [lastDecision, setLastDecision] = useState<'accepted' | 'rolled_back' | null>(null);
  const [astPassed, setAstPassed] = useState<boolean | null>(null);

  const [baselineReport, setBaselineReport] = useState<EvaluationReport | null>(null);
  const [latestReport, setLatestReport] = useState<EvaluationReport | null>(null);
  const [evalError, setEvalError] = useState<string | null>(null);
  const [cycles, setCycles] = useState<CycleRecord[]>([]);
  const [events, setEvents] = useState<FoundryEvent[]>([]);
  const [versions, setVersions] = useState<CodeVersion[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<string>('');
  const [uiError, setUiError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);

  const loadTasks = useCallback(async () => {
    try {
      const resp = await fetch('/api/tasks');
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = (await resp.json()) as { tasks: TaskItem[] };
      setTasks(data.tasks);
    } catch (err) {
      setUiError(err instanceof Error ? err.message : 'Failed to load tasks');
    }
  }, []);

  useEffect(() => {
    void loadTasks();
  }, [loadTasks]);

  useEffect(() => {
    return () => {
      wsRef.current?.close();
    };
  }, []);

  const selectedTask = tasks.find((t) => t.id === selectedTaskId) ?? tasks[0] ?? null;

  const resetViewState = () => {
    wsRef.current?.close();
    wsRef.current = null;
    setRunId(null);
    setRunStatus('idle');
    setActiveNode(null);
    setCycle(0);
    setLastMessage('');
    setLastDecision(null);
    setAstPassed(null);
    setBaselineReport(null);
    setLatestReport(null);
    setEvalError(null);
    setCycles([]);
    setEvents([]);
    setVersions([]);
    setSelectedVersionId('');
    setUiError(null);
  };

  const handleEvent = (ev: FoundryEvent) => {
    setEvents((prev) => [...prev, ev]);

    switch (ev.type) {
      case 'run_started':
        setRunStatus('running');
        setLastMessage(`Started ${ev.task} (${ev.proposer})`);
        break;
      case 'stage_changed':
        if (ev.node_id) {
          setActiveNode(ev.node_id);
          setSelectedNode(ev.node_id);
        }
        if (typeof ev.cycle === 'number') setCycle(ev.cycle);
        if (ev.message) setLastMessage(ev.message);
        break;
      case 'baseline_evaluated':
        if (ev.report) {
          setBaselineReport(ev.report);
          setLatestReport(ev.report);
        }
        if (ev.source) {
          const vid = 'v0-baseline';
          setVersions([
            {
              id: vid,
              cycle: 0,
              label: ev.report?.solver_version || 'v0-baseline',
              source: ev.source,
              status: 'baseline',
              report: ev.report,
            },
          ]);
          setSelectedVersionId(vid);
        }
        break;
      case 'proposal_generated': {
        const c = ev.cycle ?? 0;
        const vid = `c${c}-${ev.version_label || 'candidate'}`;
        setVersions((prev) => [
          ...prev,
          {
            id: vid,
            cycle: c,
            label: ev.version_label || `cycle-${c}`,
            source: ev.candidate_source || '',
            diff: ev.diff,
            status: 'proposed',
            hypothesis: ev.hypothesis,
            rationale: ev.rationale,
          },
        ]);
        setSelectedVersionId(vid);
        break;
      }
      case 'guardrails_checked':
        setAstPassed(Boolean(ev.ast_passed));
        if (!ev.ast_passed) {
          const c = ev.cycle ?? 0;
          setVersions((prev) =>
            prev.map((v) =>
              v.cycle === c && v.status === 'proposed'
                ? { ...v, status: 'rolled_back', astError: ev.ast_error }
                : v,
            ),
          );
        }
        break;
      case 'evaluation_completed':
        setEvalError(ev.error ?? null);
        if (ev.report) {
          setLatestReport(ev.report);
        }
        break;
      case 'gate_decided': {
        const decision = ev.decision ?? 'rolled_back';
        setLastDecision(decision);
        if (ev.reason) setLastMessage(ev.reason);
        if (ev.record) {
          setCycles((prev) => [...prev, ev.record!]);
        }
        const c = ev.cycle ?? 0;
        setVersions((prev) =>
          prev.map((v) =>
            v.cycle === c && v.status === 'proposed' ? { ...v, status: decision } : v,
          ),
        );
        break;
      }
      case 'control_updated':
        if (ev.status) setRunStatus(ev.status);
        break;
      case 'run_completed':
        setRunStatus('completed');
        setActiveNode(null);
        if (ev.summary) {
          setLastMessage(
            `Completed: score ${ev.summary.baseline_score.toFixed(4)} → ${ev.summary.final_score.toFixed(4)} (${ev.summary.accepted_cycles} accepted, ${ev.summary.rolled_back_cycles} rolled back)`,
          );
        }
        break;
      case 'run_stopped':
        setRunStatus('stopped');
        setActiveNode(null);
        setLastMessage('Run stopped by user.');
        break;
      case 'run_error':
        setRunStatus('error');
        setActiveNode(null);
        setUiError(ev.error || 'Run failed');
        setLastMessage(ev.error || 'Run failed');
        break;
    }
  };

  const startRun = async (stepMode = false) => {
    if (!selectedTask) return;
    resetViewState();
    setRunStatus(stepMode ? 'paused' : 'running');

    try {
      const resp = await fetch('/api/runs/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          task: selectedTask.id,
          backend,
          max_cycles: maxCycles,
          step_delay_ms: stepDelayMs,
          step_mode: stepMode,
          options: selectedTask.id === 'password_validator' ? passwordOptions : null,
          llm_api_key: llmApiKey || null,
          llm_base_url: llmBaseUrl || null,
          llm_model: llmModel || null,
        }),
      });
      if (!resp.ok) {
        const text = await resp.text();
        let detail = text || `HTTP ${resp.status}`;
        try {
          const parsed = JSON.parse(text) as { detail?: string };
          if (parsed.detail) detail = parsed.detail;
        } catch {
          // keep raw text
        }
        throw new Error(detail);
      }
      const data = (await resp.json()) as { run_id: string; status: string };
      setRunId(data.run_id);
      setRunStatus(data.status);

      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = new WebSocket(`${proto}//${window.location.host}/ws/runs/${data.run_id}`);
      wsRef.current = ws;
      ws.onmessage = (msg) => {
        try {
          const parsed = JSON.parse(msg.data) as FoundryEvent;
          handleEvent(parsed);
        } catch {
          // ignore malformed messages
        }
      };
      ws.onerror = () => {
        setUiError('WebSocket connection error');
      };
    } catch (err) {
      setRunStatus('error');
      setUiError(err instanceof Error ? err.message : 'Failed to start run');
    }
  };

  const sendControl = async (action: 'pause' | 'resume' | 'step' | 'stop') => {
    if (!runId) return;
    try {
      const resp = await fetch(`/api/runs/${runId}/control`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action }),
      });
      if (!resp.ok) {
        const text = await resp.text();
        let detail = text || `HTTP ${resp.status}`;
        try {
          const parsed = JSON.parse(text) as { detail?: string };
          if (parsed.detail) detail = parsed.detail;
        } catch {
          // keep raw text
        }
        throw new Error(detail);
      }
    } catch (err) {
      setUiError(err instanceof Error ? err.message : 'Control action failed');
    }
  };

  const isRunningOrPaused = runStatus === 'running' || runStatus === 'paused';

  return (
    <div className="foundry-shell">
      <header className="foundry-header">
        <div className="brand-block">
          <div className="brand-logo">
            <Flame size={20} />
          </div>
          <div>
            <h1>RSI Foundry</h1>
            <span className="brand-sub">Recursive Self-Improvement Workbench</span>
          </div>
        </div>

        <div className="controls-bar">
          <div className="control-group">
            <label htmlFor="task-select">Task</label>
            <select
              id="task-select"
              value={selectedTaskId}
              disabled={isRunningOrPaused}
              onChange={(e) => {
                const nextId = e.target.value;
                setSelectedTaskId(nextId);
                const nextTask = tasks.find((t) => t.id === nextId);
                if (nextTask && !nextTask.supports_mock) {
                  setBackend('llm');
                }
                setMaxCycles(nextTask?.default_cycles ?? (nextId === 'password_validator' ? 20 : 5));
                resetViewState();
              }}
            >
              {tasks.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.kind === 'custom' ? `[Custom] ${t.title}` : t.title}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={isRunningOrPaused}
              onClick={() => setCustomModalOpen(true)}
              title="Create a custom task"
            >
              <Plus size={14} /> New Task
            </button>
          </div>

          <div className="control-group">
            <label htmlFor="backend-select">Backend</label>
            <select
              id="backend-select"
              value={backend}
              disabled={isRunningOrPaused}
              onChange={(e) => setBackend(e.target.value as 'mock' | 'llm')}
            >
              <option value="mock" disabled={selectedTask ? !selectedTask.supports_mock : false}>
                Mock (Offline Demo)
              </option>
              <option value="llm">LLM (OpenAI-Compatible)</option>
            </select>
            {backend === 'llm' && (
              <button
                type="button"
                className="icon-btn"
                onClick={() => setShowLlmConfig((s) => !s)}
                title="Configure LLM API Key & Model"
                aria-label="Configure LLM settings"
              >
                <Settings2 size={16} />
              </button>
            )}
          </div>

          <div className="control-group">
            <label htmlFor="cycles-select">Cycles</label>
            <select
              id="cycles-select"
              value={maxCycles}
              disabled={isRunningOrPaused}
              onChange={(e) => setMaxCycles(Number(e.target.value))}
            >
              {[1, 2, 3, 4, 5, 10, 15, 20].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </div>

          <div className="control-group">
            <label htmlFor="speed-select">Speed</label>
            <select
              id="speed-select"
              value={stepDelayMs}
              disabled={isRunningOrPaused}
              onChange={(e) => setStepDelayMs(Number(e.target.value))}
            >
              <option value={0}>Instant</option>
              <option value={450}>Normal</option>
              <option value={1000}>Slow</option>
            </select>
          </div>

          <div className="transport-actions">
            {!isRunningOrPaused ? (
              <>
                <button type="button" className="btn btn-primary" onClick={() => void startRun(false)}>
                  <Play size={15} /> Run Foundry
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => void startRun(true)}
                  title="Start in single-step mode"
                >
                  <SkipForward size={15} /> Step Mode
                </button>
              </>
            ) : (
              <>
                {runStatus === 'paused' ? (
                  <button type="button" className="btn btn-primary" onClick={() => void sendControl('resume')}>
                    <Play size={15} /> Resume
                  </button>
                ) : (
                  <button type="button" className="btn btn-ghost" onClick={() => void sendControl('pause')}>
                    <Pause size={15} /> Pause
                  </button>
                )}
                <button type="button" className="btn btn-ghost" onClick={() => void sendControl('step')}>
                  <SkipForward size={15} /> Step
                </button>
                <button type="button" className="btn btn-danger" onClick={() => void sendControl('stop')}>
                  <Square size={14} /> Stop
                </button>
              </>
            )}
            <button
              type="button"
              className="btn btn-ghost"
              disabled={isRunningOrPaused}
              onClick={resetViewState}
              title="Reset view"
            >
              <RotateCcw size={15} />
            </button>
          </div>
        </div>
      </header>

      {showLlmConfig && backend === 'llm' && (
        <div className="llm-config-drawer">
          <label>
            <span>API Key (or env OPENAI_API_KEY / RSI_LLM_API_KEY)</span>
            <input
              type="password"
              placeholder="sk-..."
              value={llmApiKey}
              onChange={(e) => setLlmApiKey(e.target.value)}
            />
          </label>
          <label>
            <span>Base URL</span>
            <input value={llmBaseUrl} onChange={(e) => setLlmBaseUrl(e.target.value)} />
          </label>
          <label>
            <span>Model</span>
            <input value={llmModel} onChange={(e) => setLlmModel(e.target.value)} />
          </label>
        </div>
      )}

      {selectedTask && (
        <div className="task-banner">
          <div className="task-banner-meta">
            <strong>{selectedTask.title}</strong>
            <code className="entrypoint-badge">def {selectedTask.entrypoint}(...)</code>
          </div>
          <p>{selectedTask.description}</p>
        </div>
      )}

      {selectedTask?.id === 'password_validator' && (
        <div className="options-bar" aria-label="Password strength options">
          <span className="options-bar-title">Strength Rules:</span>
          <label className="option-check">
            <input
              type="checkbox"
              disabled={isRunningOrPaused}
              checked={passwordOptions.min_length >= 12}
              onChange={(e) =>
                setPasswordOptions((o) => ({ ...o, min_length: e.target.checked ? 12 : 8 }))
              }
            />
            <span>Min Length 12+ (else 8)</span>
          </label>
          {(
            [
              ['require_uppercase', 'Uppercase (A-Z)'],
              ['require_lowercase', 'Lowercase (a-z)'],
              ['require_digit', 'Digit (0-9)'],
              ['require_special', 'Special Char (!@#)'],
              ['disallow_spaces', 'No Spaces'],
              ['disallow_common', 'No Common Words'],
              ['disallow_repeats', 'No 3+ Repeats'],
              ['require_two_specials', '2+ Special Chars'],
              ['disallow_sequential', 'No Sequences (1234/abcd)'],
            ] as const
          ).map(([key, label]) => (
            <label key={key} className="option-check">
              <input
                type="checkbox"
                disabled={isRunningOrPaused}
                checked={Boolean(passwordOptions[key])}
                onChange={(e) =>
                  setPasswordOptions((o) => ({ ...o, [key]: e.target.checked }))
                }
              />
              <span>{label}</span>
            </label>
          ))}
        </div>
      )}

      {uiError && (
        <div className="ui-error-banner" role="alert">
          {uiError}
        </div>
      )}

      <main className="foundry-main">
        <PipelineGraph
          activeNode={activeNode}
          selectedNode={selectedNode}
          onSelectNode={setSelectedNode}
          cycle={cycle}
          maxCycles={maxCycles}
          lastDecision={lastDecision}
          astPassed={astPassed}
          latestReport={latestReport}
          lastMessage={lastMessage}
          runStatus={runStatus}
        />

        <div className="workspace-grid">
          <CodeInspector
            versions={versions}
            selectedVersionId={selectedVersionId}
            onSelectVersion={setSelectedVersionId}
            fallbackCode={selectedTask?.baseline_code ?? '# Loading task...'}
          />

          <TestTelemetry
            baselineReport={baselineReport}
            latestReport={latestReport}
            cycles={cycles}
            events={events}
            evalError={evalError}
          />
        </div>
      </main>

      <CustomTaskModal
        open={customModalOpen}
        onClose={() => setCustomModalOpen(false)}
        onCreated={(newTask) => {
          setTasks((prev) => [...prev.filter((t) => t.id !== newTask.id), newTask]);
          setSelectedTaskId(newTask.id);
          setBackend('llm');
          resetViewState();
        }}
      />
    </div>
  );
}
