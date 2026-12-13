import { Component, type ReactNode } from 'react';

export default class ViewBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="rounded-2xl border border-bronze bg-canvas-soft p-6">
        <h2 className="font-semibold">This page couldn’t be opened</h2>
        <p className="mt-1 text-sm text-ivory-muted">Reload the workspace to try again, or choose another page from navigation.</p>
        <button onClick={() => window.location.reload()} className="mt-4 rounded-xl bg-brand-500 px-4 py-2 text-sm font-semibold text-ink">
          Reload workspace
        </button>
      </div>
    );
  }
}
