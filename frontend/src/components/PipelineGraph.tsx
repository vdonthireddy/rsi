import React from 'react';
import {
  CheckCircle2,
  Code2,
  Cpu,
  FlaskConical,
  GitBranch,
  RotateCcw,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import type { EvaluationReport, NodeId } from '../types';

interface PipelineGraphProps {
  activeNode: NodeId | null;
  selectedNode: NodeId;
  onSelectNode: (node: NodeId) => void;
  cycle: number;
  maxCycles: number;
  lastDecision: 'accepted' | 'rolled_back' | null;
  astPassed: boolean | null;
  latestReport: EvaluationReport | null;
  lastMessage: string;
  runStatus: string;
}

interface NodeMeta {
  id: NodeId;
  label: string;
  subtitle: string;
  x: number;
  y: number;
  icon: React.ReactNode;
}

const NODES: NodeMeta[] = [
  {
    id: 'baseline',
    label: 'Task & Baseline',
    subtitle: 'Locked tests + v0',
    x: 24,
    y: 44,
    icon: <Code2 size={17} />,
  },
  {
    id: 'proposer',
    label: 'Proposer / Fixer',
    subtitle: 'Analyze & patch bugs',
    x: 228,
    y: 44,
    icon: <Sparkles size={17} />,
  },
  {
    id: 'guardrails',
    label: 'AST & Guardrails',
    subtitle: 'Safety + SHA-256',
    x: 432,
    y: 44,
    icon: <ShieldCheck size={17} />,
  },
  {
    id: 'runner',
    label: 'Subprocess Runner',
    subtitle: 'Execute code & tests',
    x: 636,
    y: 44,
    icon: <FlaskConical size={17} />,
  },
  {
    id: 'evaluator',
    label: 'Evaluator & Gate',
    subtitle: 'Score & regression check',
    x: 840,
    y: 44,
    icon: <Cpu size={17} />,
  },
  {
    id: 'gate_accept',
    label: 'Promote (Accept)',
    subtitle: 'Update best solver',
    x: 636,
    y: 196,
    icon: <CheckCircle2 size={17} />,
  },
  {
    id: 'gate_rollback',
    label: 'Roll Back',
    subtitle: 'Restore previous best',
    x: 360,
    y: 196,
    icon: <RotateCcw size={17} />,
  },
];

interface EdgeDef {
  id: string;
  from: NodeId;
  to: NodeId;
  d: string;
  label?: string;
  labelX?: number;
  labelY?: number;
  tone?: 'default' | 'accept' | 'rollback';
}

const EDGES: EdgeDef[] = [
  {
    id: 'baseline->proposer',
    from: 'baseline',
    to: 'proposer',
    d: 'M 192 84 L 222 84',
    tone: 'default',
  },
  {
    id: 'proposer->guardrails',
    from: 'proposer',
    to: 'guardrails',
    d: 'M 396 84 L 426 84',
    tone: 'default',
  },
  {
    id: 'guardrails->runner',
    from: 'guardrails',
    to: 'runner',
    d: 'M 600 84 L 630 84',
    tone: 'default',
  },
  {
    id: 'runner->evaluator',
    from: 'runner',
    to: 'evaluator',
    d: 'M 804 84 L 834 84',
    tone: 'default',
  },
  {
    id: 'evaluator->gate_accept',
    from: 'evaluator',
    to: 'gate_accept',
    d: 'M 924 126 C 924 176, 855 236, 810 236',
    label: 'PASS',
    labelX: 882,
    labelY: 190,
    tone: 'accept',
  },
  {
    id: 'evaluator->gate_rollback',
    from: 'evaluator',
    to: 'gate_rollback',
    d: 'M 884 126 C 884 162, 540 162, 464 192',
    label: 'REGRESS / FAIL',
    labelX: 678,
    labelY: 152,
    tone: 'rollback',
  },
  {
    id: 'guardrails->gate_rollback',
    from: 'guardrails',
    to: 'gate_rollback',
    d: 'M 516 126 L 456 192',
    label: 'AST BLOCK',
    labelX: 510,
    labelY: 162,
    tone: 'rollback',
  },
  {
    id: 'gate_accept->proposer',
    from: 'gate_accept',
    to: 'proposer',
    d: 'M 636 244 C 580 290, 290 290, 290 132',
    label: 'Next Cycle',
    labelX: 465,
    labelY: 274,
    tone: 'accept',
  },
  {
    id: 'gate_rollback->proposer',
    from: 'gate_rollback',
    to: 'proposer',
    d: 'M 360 236 C 312 236, 312 170, 312 132',
    label: 'Retry / Fix',
    labelX: 280,
    labelY: 186,
    tone: 'rollback',
  },
];

function isEdgeActive(edge: EdgeDef, activeNode: NodeId | null, lastDecision: 'accepted' | 'rolled_back' | null, astPassed: boolean | null): boolean {
  if (!activeNode) return false;
  if (activeNode === 'proposer' && (edge.id === 'baseline->proposer' || (edge.id === 'gate_accept->proposer' && lastDecision === 'accepted') || (edge.id === 'gate_rollback->proposer' && lastDecision === 'rolled_back'))) {
    return true;
  }
  if (activeNode === 'guardrails' && edge.id === 'proposer->guardrails') return true;
  if (activeNode === 'runner' && edge.id === 'guardrails->runner') return true;
  if (activeNode === 'evaluator' && edge.id === 'runner->evaluator') return true;
  if (activeNode === 'gate_accept' && edge.id === 'evaluator->gate_accept') return true;
  if (activeNode === 'gate_rollback') {
    if (astPassed === false && edge.id === 'guardrails->gate_rollback') return true;
    if (astPassed !== false && edge.id === 'evaluator->gate_rollback') return true;
  }
  return false;
}

export const PipelineGraph: React.FC<PipelineGraphProps> = ({
  activeNode,
  selectedNode,
  onSelectNode,
  cycle,
  maxCycles,
  lastDecision,
  astPassed,
  latestReport,
  lastMessage,
  runStatus,
}) => {
  const getNodeMetric = (id: NodeId): string | null => {
    if (id === 'baseline' && latestReport) {
      return `v0 / ${latestReport.total_cases} cases`;
    }
    if (id === 'proposer' && cycle > 0) {
      return `Cycle ${cycle}/${maxCycles}`;
    }
    if (id === 'guardrails' && astPassed !== null) {
      return astPassed ? 'AST + SHA OK' : 'AST Blocked';
    }
    if (id === 'runner' && latestReport) {
      return `${latestReport.cases_passed}/${latestReport.total_cases} passed`;
    }
    if (id === 'evaluator' && latestReport) {
      return `Score ${latestReport.composite_score.toFixed(4)}`;
    }
    if (id === 'gate_accept' && lastDecision === 'accepted') {
      return 'Promoted';
    }
    if (id === 'gate_rollback' && lastDecision === 'rolled_back') {
      return 'Rolled Back';
    }
    return null;
  };

  return (
    <section className="foundry-panel pipeline-section" aria-label="Live RSI Pipeline Graph">
      <div className="panel-header">
        <div className="panel-title-group">
          <GitBranch size={16} className="accent-icon" />
          <h2>Live RSI Execution Pipeline</h2>
          <span className={`status-pill status-${runStatus}`}>
            {runStatus === 'running' && cycle > 0 ? `Running Cycle ${cycle}/${maxCycles}` : runStatus.toUpperCase()}
          </span>
        </div>
        <p className="pipeline-live-msg" aria-live="polite">
          {lastMessage || 'Select a task and click Run Foundry to watch the self-improvement loop.'}
        </p>
      </div>

      <div className="pipeline-canvas-scroll">
        <div className="pipeline-canvas">
          <svg
            className="pipeline-svg"
            viewBox="0 0 1032 300"
            preserveAspectRatio="xMinYMin meet"
            aria-hidden="true"
          >
            <defs>
              <marker id="arrow-default" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                <path d="M 0 1 L 7 4 L 0 7 z" fill="#64748b" />
              </marker>
              <marker id="arrow-active" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                <path d="M 0 1 L 7 4 L 0 7 z" fill="#38bdf8" />
              </marker>
              <marker id="arrow-accept" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                <path d="M 0 1 L 7 4 L 0 7 z" fill="#34d399" />
              </marker>
              <marker id="arrow-rollback" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                <path d="M 0 1 L 7 4 L 0 7 z" fill="#f59e0b" />
              </marker>
            </defs>

            {EDGES.map((edge) => {
              const active = isEdgeActive(edge, activeNode, lastDecision, astPassed);
              const stroke = active
                ? edge.tone === 'accept'
                  ? '#34d399'
                  : edge.tone === 'rollback'
                    ? '#f59e0b'
                    : '#38bdf8'
                : edge.tone === 'accept'
                  ? 'rgba(52, 211, 153, 0.35)'
                  : edge.tone === 'rollback'
                    ? 'rgba(245, 158, 11, 0.35)'
                    : 'rgba(148, 163, 184, 0.35)';
              const marker = active
                ? edge.tone === 'accept'
                  ? 'url(#arrow-accept)'
                  : edge.tone === 'rollback'
                    ? 'url(#arrow-rollback)'
                    : 'url(#arrow-active)'
                : edge.tone === 'accept'
                  ? 'url(#arrow-accept)'
                  : edge.tone === 'rollback'
                    ? 'url(#arrow-rollback)'
                    : 'url(#arrow-default)';

              return (
                <g key={edge.id}>
                  <path
                    d={edge.d}
                    fill="none"
                    stroke={stroke}
                    strokeWidth={active ? 3 : 2}
                    strokeDasharray={active ? '8 5' : undefined}
                    className={active ? 'edge-animated' : ''}
                    markerEnd={marker}
                  />
                  {edge.label && (
                    <text
                      x={edge.labelX}
                      y={edge.labelY}
                      className={`edge-label edge-label-${edge.tone ?? 'default'} ${active ? 'is-active' : ''}`}
                    >
                      {edge.label}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>

          {NODES.map((node) => {
            const isActive = activeNode === node.id;
            const isSelected = selectedNode === node.id;
            const metric = getNodeMetric(node.id);
            const toneClass =
              node.id === 'gate_accept'
                ? 'node-accept'
                : node.id === 'gate_rollback'
                  ? 'node-rollback'
                  : '';

            return (
              <button
                key={node.id}
                type="button"
                onClick={() => onSelectNode(node.id)}
                className={`pipeline-node ${toneClass} ${isActive ? 'is-active' : ''} ${isSelected ? 'is-selected' : ''}`}
                style={{ left: `${node.x}px`, top: `${node.y}px` }}
              >
                <div className="node-top">
                  <span className="node-icon">{node.icon}</span>
                  <span className="node-title">{node.label}</span>
                </div>
                <div className="node-sub">{node.subtitle}</div>
                {metric && <div className="node-metric">{metric}</div>}
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
};
