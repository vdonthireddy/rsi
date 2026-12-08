import React, { useState } from 'react';
import { Code2, FileDiff, History } from 'lucide-react';
import type { CodeVersion } from '../types';

interface CodeInspectorProps {
  versions: CodeVersion[];
  selectedVersionId: string;
  onSelectVersion: (id: string) => void;
  fallbackCode: string;
}

export const CodeInspector: React.FC<CodeInspectorProps> = ({
  versions,
  selectedVersionId,
  onSelectVersion,
  fallbackCode,
}) => {
  const [viewMode, setViewMode] = useState<'code' | 'diff'>('code');

  const activeVersion =
    versions.find((v) => v.id === selectedVersionId) ??
    versions[versions.length - 1] ??
    null;

  const codeToShow = activeVersion ? activeVersion.source : fallbackCode;
  const diffToShow = activeVersion?.diff || '';

  return (
    <section className="foundry-panel code-panel" aria-label="Live Code and Diff Inspector">
      <div className="panel-header">
        <div className="panel-title-group">
          <Code2 size={16} className="accent-icon" />
          <h2>Live Solver Code &amp; Bug-Fix Diff</h2>
        </div>

        <div className="segmented-tabs" role="tablist" aria-label="Code view mode">
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'code'}
            className={`tab-btn ${viewMode === 'code' ? 'is-active' : ''}`}
            onClick={() => setViewMode('code')}
          >
            <Code2 size={14} /> Code
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'diff'}
            className={`tab-btn ${viewMode === 'diff' ? 'is-active' : ''}`}
            onClick={() => setViewMode('diff')}
            disabled={!diffToShow}
          >
            <FileDiff size={14} /> Diff
          </button>
        </div>
      </div>

      {versions.length > 0 && (
        <div className="version-strip" aria-label="Solver versions">
          <span className="version-strip-label">
            <History size={13} /> Versions:
          </span>
          {versions.map((v) => (
            <button
              key={v.id}
              type="button"
              onClick={() => onSelectVersion(v.id)}
              className={`version-pill version-${v.status} ${v.id === activeVersion?.id ? 'is-selected' : ''}`}
              title={v.hypothesis || v.label}
            >
              <span>C{v.cycle}: {v.label}</span>
              {v.status === 'rolled_back' && <span className="pill-tag">ROLLED BACK</span>}
              {v.status === 'accepted' && <span className="pill-tag">KEPT</span>}
            </button>
          ))}
        </div>
      )}

      {activeVersion?.hypothesis && (
        <div className="hypothesis-banner">
          <strong>Hypothesis:</strong> {activeVersion.hypothesis}
          {activeVersion.rationale ? <span className="rationale-text"> — {activeVersion.rationale}</span> : null}
          {activeVersion.astError ? (
            <div className="ast-error-inline">AST Guardrail Error: {activeVersion.astError}</div>
          ) : null}
        </div>
      )}

      <div className="code-scroll">
        {viewMode === 'diff' && diffToShow ? (
          <pre className="code-pre diff-pre">
            {diffToShow.split('\n').map((line, idx) => {
              const cls = line.startsWith('+') && !line.startsWith('+++')
                ? 'diff-add'
                : line.startsWith('-') && !line.startsWith('---')
                  ? 'diff-del'
                  : line.startsWith('@@')
                    ? 'diff-hunk'
                    : '';
              return (
                <div key={idx} className={`code-line ${cls}`}>
                  <span className="line-no">{idx + 1}</span>
                  <span className="line-text">{line || ' '}</span>
                </div>
              );
            })}
          </pre>
        ) : (
          <pre className="code-pre">
            {codeToShow.split('\n').map((line, idx) => (
              <div key={idx} className="code-line">
                <span className="line-no">{idx + 1}</span>
                <span className="line-text">{line || ' '}</span>
              </div>
            ))}
          </pre>
        )}
      </div>
    </section>
  );
};
