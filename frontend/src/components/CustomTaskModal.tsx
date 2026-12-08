import React, { useEffect, useRef, useState } from 'react';
import { Plus, X } from 'lucide-react';
import type { TaskItem } from '../types';

interface CustomTaskModalProps {
  open: boolean;
  onClose: () => void;
  onCreated: (task: TaskItem) => void;
}

const DEFAULT_CODE = `"""Custom task baseline solver."""

SOLVER_VERSION = "v0-baseline"


def solve(data: dict) -> list:
    # Buggy starter: forgets to sort or deduplicate
    return list(data.get("numbers", []))
`;

const DEFAULT_TESTS = JSON.stringify(
  [
    {
      case_id: 'basic_sort_dedup',
      tags: ['sorting', 'dedup'],
      input: { numbers: [3, 1, 2, 3, 2] },
      expected: [1, 2, 3],
    },
    {
      case_id: 'negatives',
      tags: ['negatives'],
      input: { numbers: [-5, 0, -5, 10] },
      expected: [-5, 0, 10],
    },
    {
      case_id: 'empty',
      tags: ['edge_cases'],
      input: { numbers: [] },
      expected: [],
    },
  ],
  null,
  2,
);

export const CustomTaskModal: React.FC<CustomTaskModalProps> = ({ open, onClose, onCreated }) => {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState('Unique Sorted Numbers');
  const [description, setDescription] = useState(
    'Given {"numbers": list[int]}, return a sorted list of unique integers in ascending order.',
  );
  const [entrypoint, setEntrypoint] = useState('solve');
  const [baselineCode, setBaselineCode] = useState(DEFAULT_CODE);
  const [testsJson, setTestsJson] = useState(DEFAULT_TESTS);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (open && !dlg.open) {
      dlg.showModal();
    } else if (!open && dlg.open) {
      dlg.close();
    }
  }, [open]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    let parsedTests: unknown;
    try {
      parsedTests = JSON.parse(testsJson);
      if (!Array.isArray(parsedTests) || parsedTests.length === 0) {
        throw new Error('Test cases must be a non-empty JSON array.');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid JSON in test cases');
      return;
    }

    setSubmitting(true);
    try {
      const resp = await fetch('/api/tasks/custom', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          description,
          entrypoint,
          baseline_code: baselineCode,
          test_cases: parsedTests,
        }),
      });
      if (!resp.ok) {
        const msg = await resp.text();
        throw new Error(msg || `HTTP ${resp.status}`);
      }
      const data = (await resp.json()) as { task: TaskItem };
      onCreated(data.task);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create task');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="foundry-dialog"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <form onSubmit={handleSubmit} className="dialog-form">
        <div className="dialog-head">
          <h3>Create Custom Foundry Task</h3>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close modal">
            <X size={18} />
          </button>
        </div>

        <p className="dialog-hint">
          Define any Python task, starter/buggy code, and locked test cases. Use the LLM backend to iteratively fix bugs and pass all tests.
        </p>

        <div className="form-grid">
          <label className="form-field">
            <span>Task Name</span>
            <input value={name} onChange={(e) => setName(e.target.value)} required />
          </label>
          <label className="form-field">
            <span>Entrypoint Function</span>
            <input value={entrypoint} onChange={(e) => setEntrypoint(e.target.value)} required />
          </label>
        </div>

        <label className="form-field">
          <span>Task Specification / Goal</span>
          <textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} required />
        </label>

        <label className="form-field">
          <span>Starter / Buggy Python Code</span>
          <textarea
            rows={7}
            className="mono-textarea"
            value={baselineCode}
            onChange={(e) => setBaselineCode(e.target.value)}
            required
          />
        </label>

        <label className="form-field">
          <span>Locked Test Cases (JSON Array)</span>
          <textarea
            rows={7}
            className="mono-textarea"
            value={testsJson}
            onChange={(e) => setTestsJson(e.target.value)}
            required
          />
        </label>

        {error && <div className="form-error">{error}</div>}

        <div className="dialog-actions">
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            <Plus size={15} /> {submitting ? 'Saving...' : 'Create Task'}
          </button>
        </div>
      </form>
    </dialog>
  );
};
