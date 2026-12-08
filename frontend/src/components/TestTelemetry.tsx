import React, { useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Terminal, TrendingUp } from 'lucide-react';
import type { CycleRecord, EvaluationReport, FoundryEvent } from '../types';

interface TestTelemetryProps {
  baselineReport: EvaluationReport | null;
  latestReport: EvaluationReport | null;
  cycles: CycleRecord[];
  events: FoundryEvent[];
  evalError: string | null;
}

export const TestTelemetry: React.FC<TestTelemetryProps> = ({
  baselineReport,
  latestReport,
  cycles,
  events,
  evalError,
}) => {
  const [tab, setTab] = useState<'tests' | 'chart' | 'logs'>('tests');

  const scorePoints = [
    ...(baselineReport
      ? [{ label: 'v0', score: baselineReport.composite_score, decision: 'accepted' as const }]
      : []),
    ...cycles.map((c) => ({
      label: `C${c.cycle}`,
      score: c.after_score ?? c.before_score,
      decision: c.decision,
    })),
  ];

  return (
    <section className="foundry-panel telemetry-panel" aria-label="Test Results and Metrics">
      <div className="panel-header">
        <div className="panel-title-group">
          <Activity size={16} className="accent-icon" />
          <h2>Tests, Failures &amp; Metrics</h2>
        </div>

        <div className="segmented-tabs" role="tablist" aria-label="Telemetry view">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'tests'}
            className={`tab-btn ${tab === 'tests' ? 'is-active' : ''}`}
            onClick={() => setTab('tests')}
          >
            <AlertTriangle size={14} /> Tests ({latestReport ? `${latestReport.cases_passed}/${latestReport.total_cases}` : '—'})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'chart'}
            className={`tab-btn ${tab === 'chart' ? 'is-active' : ''}`}
            onClick={() => setTab('chart')}
          >
            <TrendingUp size={14} /> Score Chart
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'logs'}
            className={`tab-btn ${tab === 'logs' ? 'is-active' : ''}`}
            onClick={() => setTab('logs')}
          >
            <Terminal size={14} /> Event Log ({events.length})
          </button>
        </div>
      </div>

      {latestReport && (
        <div className="kpi-grid">
          <div className="kpi-card">
            <span className="kpi-label">Composite Score</span>
            <span className="kpi-value">{latestReport.composite_score.toFixed(4)}</span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Accuracy</span>
            <span className="kpi-value">{(latestReport.accuracy * 100).toFixed(1)}%</span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Benchmark Cases</span>
            <span className="kpi-value">
              {latestReport.cases_passed}/{latestReport.total_cases}
            </span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Unit Tests</span>
            <span className="kpi-value">
              {latestReport.unit_tests_passed}/{latestReport.unit_tests_total}
            </span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Avg Latency</span>
            <span className="kpi-value">{latestReport.avg_latency_ms.toFixed(2)} ms</span>
          </div>
        </div>
      )}

      {evalError && (
        <div className="eval-error-box">
          <strong>Subprocess Crash / Timeout:</strong> {evalError}
        </div>
      )}

      <div className="telemetry-body">
        {tab === 'tests' && (
          <div className="failures-list">
            {!latestReport ? (
              <div className="empty-state">Run the Foundry to see live test execution and failure diagnostics.</div>
            ) : latestReport.failures.length === 0 ? (
              <div className="all-pass-banner">
                <CheckCircle2 size={18} />
                <span>
                  All {latestReport.total_cases} benchmark cases and {latestReport.unit_tests_total} unit tests passed!
                </span>
              </div>
            ) : (
              latestReport.failures.map((f) => (
                <article key={f.case_id} className="failure-card">
                  <div className="failure-head">
                    <span className="failure-id">{f.case_id}</span>
                    <div className="failure-tags">
                      {f.tags.map((t) => (
                        <span key={t} className="tag-chip">
                          {t}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="failure-io">
                    <div>
                      <span className="io-label">Input:</span> <code>{f.input_text}</code>
                    </div>
                    <div>
                      <span className="io-label">Expected:</span> <code>{JSON.stringify(f.expected)}</code>
                    </div>
                    <div>
                      <span className="io-label">Actual:</span> <code>{JSON.stringify(f.actual)}</code>
                    </div>
                    {f.error && <div className="failure-err">{f.error}</div>}
                  </div>
                </article>
              ))
            )}
          </div>
        )}

        {tab === 'chart' && (
          <div className="chart-wrap">
            {scorePoints.length === 0 ? (
              <div className="empty-state">Score trajectory will appear once baseline evaluation completes.</div>
            ) : (
              <>
                <svg viewBox="0 0 520 170" className="score-chart-svg" role="img" aria-label="Composite Score by Cycle">
                  <line x1="40" y1="20" x2="40" y2="140" stroke="rgba(148,163,184,0.3)" />
                  <line x1="40" y1="140" x2="500" y2="140" stroke="rgba(148,163,184,0.3)" />
                  <text x="8" y="25" className="chart-axis-text">1.0</text>
                  <text x="8" y="82" className="chart-axis-text">0.5</text>
                  <text x="8" y="142" className="chart-axis-text">0.0</text>

                  {scorePoints.length > 1 && (
                    <polyline
                      fill="none"
                      stroke="#38bdf8"
                      strokeWidth="2.5"
                      points={scorePoints
                        .map((pt, i) => {
                          const x = 60 + (i * 410) / Math.max(1, scorePoints.length - 1);
                          const y = 140 - pt.score * 116;
                          return `${x},${y}`;
                        })
                        .join(' ')}
                    />
                  )}

                  {scorePoints.map((pt, i) => {
                    const x = 60 + (i * 410) / Math.max(1, scorePoints.length - 1);
                    const y = 140 - pt.score * 116;
                    const fill = pt.decision === 'accepted' ? '#34d399' : '#f59e0b';
                    return (
                      <g key={pt.label}>
                        <circle cx={x} cy={y} r="5.5" fill={fill} stroke="#0f172a" strokeWidth="1.5" />
                        <text x={x} y="158" textAnchor="middle" className="chart-axis-text">
                          {pt.label}
                        </text>
                        <text x={x} y={y - 10} textAnchor="middle" className="chart-val-text">
                          {pt.score.toFixed(2)}
                        </text>
                      </g>
                    );
                  })}
                </svg>
                <div className="cycle-table-wrap">
                  <table className="cycle-table">
                    <thead>
                      <tr>
                        <th>Cycle</th>
                        <th>Candidate</th>
                        <th>Score</th>
                        <th>Decision</th>
                      </tr>
                    </thead>
                    <tbody>
                      {cycles.map((c) => (
                        <tr key={c.cycle}>
                          <td>#{c.cycle}</td>
                          <td>{c.proposed_version}</td>
                          <td>
                            {c.before_score.toFixed(3)} → {c.after_score !== null ? c.after_score.toFixed(3) : 'ERR'}
                          </td>
                          <td>
                            <span className={`decision-badge decision-${c.decision}`}>
                              {c.decision === 'accepted' ? 'ACCEPTED' : 'ROLLED BACK'}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        )}

        {tab === 'logs' && (
          <div className="event-log-list">
            {events.length === 0 ? (
              <div className="empty-state">No events yet.</div>
            ) : (
              [...events].reverse().map((ev, i) => (
                <div key={i} className="log-row">
                  <span className="log-type">{ev.type}</span>
                  <span className="log-msg">
                    {ev.message || ev.reason || ev.error || (ev.version_label ? `Proposed ${ev.version_label}` : '')}
                  </span>
                </div>
              ))
            )}
          </div>
        )}
      </div>
    </section>
  );
};
