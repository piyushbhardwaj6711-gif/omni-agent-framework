import { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Download, FileSpreadsheet, Loader2, Pause, Play, Send, Upload } from 'lucide-react';
import { api } from '../../services/api';
import type { WhatsAppStatus, WhatsAppTemplateItem } from '../../services/connectorTypes';

interface Batch {
  id: string;
  filename: string;
  state: 'preview' | 'imported' | 'running' | 'paused' | 'complete';
  created_at: string;
  phone_column: string;
  local_india: boolean;
  reason?: string;
}
interface Row {
  row_number: number;
  phone?: string;
  fields: Record<string, string>;
  status: string;
  no_reply: boolean;
  error?: string;
}
interface Detail extends Batch {
  rows: Row[];
  created: number;
  existing: number;
  no_reply: number;
  personal: boolean;
  headers: string[];
  counts: Record<string, number>;
  pattern?: string;
  template?: string;
}

const pageSize = 50;
const field = 'w-full min-w-0 rounded-xl border border-bronze bg-canvas-overlay px-3 py-2 text-base sm:text-sm text-ivory';
const button = 'inline-flex items-center justify-center gap-2 rounded-xl border border-bronze bg-canvas-overlay px-3 py-2 text-xs font-medium text-ivory hover:border-bronze-light transition-colors disabled:opacity-50';
const primary = 'inline-flex items-center justify-center gap-2 rounded-xl border border-brand-600/30 bg-brand-500 px-3.5 py-2 text-xs font-semibold text-ink hover:bg-brand-hover transition-colors disabled:opacity-50';
const message = (error: unknown) => error instanceof Error ? error.message : 'Could not reach WhatsApp. Try again.';
const statusLabel = (s: string) => s === 'no_reply' ? 'No reply yet' : s === 'review' ? 'Awaiting review' : s.charAt(0).toUpperCase() + s.slice(1);
const statusBadgeClass = (s: string) => {
  if (['valid', 'sent', 'delivered', 'read', 'replied'].includes(s)) {
    return 'border-success-600/40 bg-success-100 text-success-700';
  }
  if (['duplicate', 'no_reply', 'paused'].includes(s)) {
    return 'border-warning-600/40 bg-warning-100 text-warning-700';
  }
  if (['invalid', 'rejected', 'cancelled', 'failed'].includes(s)) {
    return 'border-danger-600/45 bg-danger-100 text-danger-700';
  }
  if (['review', 'pending'].includes(s)) {
    return 'border-brand-500/40 bg-brand-100 text-brand-800';
  }
  return 'border-bronze bg-canvas-soft text-ivory-muted';
};

function preview(pattern: string, row: Row) {
  return pattern.replace(/{{\s*([^{}]+?)\s*}}/g, (_, key: string) =>
    row.fields[key.trim()] || '[Missing ' + key.trim() + ']');
}

export default function BatchPanel({
  connection,
  templates,
  onReview,
  selectedBatchId,
  onSelectBatchId,
  statusFilter,
  onStatusFilterChange,
  offset: controlledOffset,
  onOffsetChange,
}: {
  onReview: () => void;
  connection: WhatsAppStatus | null;
  templates: WhatsAppTemplateItem[];
  selectedBatchId?: string;
  onSelectBatchId?: (batchId: string) => void;
  statusFilter?: string;
  onStatusFilterChange?: (status: string) => void;
  offset?: number;
  onOffsetChange?: (next: number) => void;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const currentFile = useRef<File | null>(null);
  const locked = useRef(false);
  const tableScrollRef = useRef<HTMLDivElement>(null);
  const [tableScrollCue, setTableScrollCue] = useState({ hasOverflow: false, canLeft: false, canRight: false });
  const [list, setList] = useState<Batch[]>([]);
  const [uncontrolledId, setUncontrolledId] = useState('');
  const [batch, setBatch] = useState<Detail | null>(null);
  const [uncontrolledFilter, setUncontrolledFilter] = useState('');
  const [uncontrolledOffset, setUncontrolledOffset] = useState(0);

  const id = selectedBatchId !== undefined ? selectedBatchId : uncontrolledId;
  const setId = (next: string) => {
    if (onSelectBatchId) onSelectBatchId(next);
    else setUncontrolledId(next);
  };
  const filter = statusFilter !== undefined ? statusFilter : uncontrolledFilter;
  const setFilter = (next: string) => {
    if (onStatusFilterChange) onStatusFilterChange(next);
    else setUncontrolledFilter(next);
  };
  const offset = controlledOffset !== undefined ? controlledOffset : uncontrolledOffset;
  const setOffset = (next: number | ((prev: number) => number)) => {
    const resolved = typeof next === 'function' ? next(offset) : next;
    if (onOffsetChange) onOffsetChange(resolved);
    else setUncontrolledOffset(resolved);
  };
  const [pattern, setPattern] = useState('');
  const [tpl, setTpl] = useState('');
  const [consent, setConsent] = useState(false);
  const [local, setLocal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [loadError, setLoadError] = useState('');
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let active = true;
    api.whatsappBatch<Batch[]>('').then(items => {
      if (active) setList(Array.isArray(items) ? items : []);
    }).catch(err => { if (active) setError(message(err)); });
    return () => { active = false; };
  }, [version]);

  useEffect(() => {
    if (!id) return;
    let active = true;
    let timer: number;
    const poll = async () => {
      try {
        const result = await api.whatsappBatch<Detail>(`/${id}?status=${filter}&offset=${offset}&limit=${pageSize}`);
        if (!active) return;
        setBatch(result);
        setLoadError('');
        setList(items => (Array.isArray(items) ? items : []).map(item => item.id === id ? result : item));
        if (!result.rows.length && offset > 0) setOffset(0);
        if (result.state === 'preview') return;
      } catch (err) {
        if (active) setLoadError(message(err));
      }
      if (active) timer = window.setTimeout(poll, document.hidden ? 15000 : 3000);
    };
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, [id, filter, offset, version]);

  const run = async (action: () => Promise<void>) => {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
      locked.current = false;
    }
  };

  const select = (next: string) => {
    setBatch(null);
    setFilter('');
    setOffset(0);
    setConsent(false);
    setPattern('');
    setTpl('');
    setLoadError('');
    setError('');
    setId(next);
  };

  const upload = (file: File, column = '', india = local) => run(async () => {
    setConsent(false);
    if (file.size === 0 || file.size > 5 * 1024 * 1024) throw new Error('Choose a non-empty file up to 5 MB.');
    const params = new URLSearchParams({ filename: file.name, phone_column: column, local_india: String(india) });
    const result = await api.whatsappBatch<Batch>('/preview?' + params, { method: 'POST', body: file });
    const remapping = file === currentFile.current;
    currentFile.current = file;
    select(result.id);
    if (remapping) { setPattern(pattern); setTpl(tpl); }
    setLocal(india);
    setVersion(v => v + 1);
  });

  const change = (action: 'import' | 'start' | 'pause' | 'resume') => run(async () => {
    const template = templates.find(t => t.name + '/' + t.language === tpl);
    if (action === 'start' && tpl && !template) throw new Error('Choose an available approved template.');
    const result = await api.whatsappBatch<Batch>(`/${id}/${action}`, {
      method: 'POST',
      body: action === 'start' ? JSON.stringify({ pattern, consent, template: template?.name, language: template?.language }) : undefined,
    });
    setBatch(old => old ? { ...old, ...result } : old);
    setFilter('');
    setOffset(0);
    setVersion(v => v + 1);
  });

  const download = () => run(async () => {
    const blob = await api.whatsappBatch<Blob>('/' + id + '/export');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'whatsapp-' + id + '.csv';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  });

  const draft = batch?.state === 'preview' || batch?.state === 'imported';
  const personal = connection?.transport === 'wa_web_bridge';
  const followUp = (row: Row) => run(async () => {
    await api.whatsappReview('/draft', { method: 'POST', body: JSON.stringify({ batch_id: id, row_number: row.row_number }) });
    onReview();
  });
  const updateTableScrollCue = useCallback(() => {
    const el = tableScrollRef.current;
    if (!el) return;
    const hasOverflow = el.scrollWidth > el.clientWidth + 2;
    const canLeft = el.scrollLeft > 4;
    const canRight = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    setTableScrollCue((prev) =>
      prev.hasOverflow === hasOverflow && prev.canLeft === canLeft && prev.canRight === canRight
        ? prev
        : { hasOverflow, canLeft, canRight },
    );
  }, []);

  useEffect(() => {
    const el = tableScrollRef.current;
    if (!el) return;
    updateTableScrollCue();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(updateTableScrollCue);
    ro.observe(el);
    return () => ro.disconnect();
  }, [batch, updateTableScrollCue]);

  const scrollTableBy = (delta: number) => {
    tableScrollRef.current?.scrollBy({ left: delta, behavior: 'smooth' });
  };

  const counts = batch?.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const matched = filter === 'no_reply' ? batch?.no_reply || 0 : filter ? counts[filter] || 0 : total;
  const valid = counts.valid || 0;
  const sentLikeCount =
    (counts.sent || 0) +
    (counts.delivered || 0) +
    (counts.read || 0) +
    (counts.replied || 0);
  const reviewCount = counts.review || 0;
  const pendingCount = counts.pending || 0;
  const approved = templates.filter(t => t.status === 'APPROVED');
  const outcomeStatuses = ['review', 'rejected', 'cancelled'].filter(
    (s) => batch?.personal || (counts[s] || 0) > 0,
  );
  const candidateStatuses = [...(draft ? ['valid'] : ['pending', 'sent', 'delivered', 'read', 'replied', 'no_reply', 'failed', ...outcomeStatuses]), 'duplicate', 'invalid'];
  const statuses = candidateStatuses.filter((s) => {
    if (s === filter) return true;
    if (s === 'no_reply') return (batch?.no_reply || 0) > 0;
    return (counts[s] || 0) > 0;
  });
  const ready = connection?.connected && !connection.automation_paused;
  const completeSummary = reviewCount
    ? `${reviewCount} staged in Review messages`
    : sentLikeCount > 0
      ? `Sent ${sentLikeCount} · ${counts.replied ? `${counts.replied} replied` : 'tracking replies'}`
      : 'Finished · 0 messages sent';

  return (
    <section className="min-h-0 flex-1 overflow-y-auto bg-canvas p-3 sm:p-5" aria-label="Bulk messages">
      <div className="mx-auto max-w-6xl space-y-4 text-sm text-ivory">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">Bulk messages</h2>
            <p className="mt-1 text-xs text-ivory-muted">Review your contacts, personalize a message and follow delivery.</p>
          </div>
          <div className="flex max-w-full flex-wrap gap-2">
            <select className={field + ' sm:max-w-80'} aria-label="Recent batches" value={id} disabled={busy}
              onChange={e => { currentFile.current = null; select(e.target.value); }}>
              <option value="">New upload</option>
              {list.map(item => <option value={item.id} key={item.id}>{item.filename} · {item.state} · {new Date(item.created_at + 'Z').toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</option>)}
            </select>
            {id && <button className={button} disabled={busy} onClick={() => fileInput.current?.click()}><Upload size={15} />New file</button>}
          </div>
        </div>
        <input ref={fileInput} type="file" className="hidden" accept=".csv,.xlsx,.xls" aria-label="Upload contacts"
          onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void upload(file); }} />
        {(!ready || !connection) && <p className="rounded-xl border border-bronze bg-canvas-soft p-3 text-xs" role="status">
          {connection?.connected ? 'Resume automation to send messages.' : 'Link WhatsApp in Connectors to send. You can still save contacts.'}
        </p>}
        {(error || loadError) && <p role="alert" className="break-words rounded-xl border border-danger-200 bg-danger-100 px-4 py-3 text-danger-700">{error || loadError}</p>}
        {!id ? (
          <div className="rounded-2xl border border-dashed border-bronze bg-canvas-overlay px-4 py-10 text-center">
            <FileSpreadsheet className="mx-auto mb-4 text-brand-600" size={34} />
            <h3 className="font-semibold">Upload a contact list</h3>
            <p className="mx-auto mt-2 max-w-md text-xs leading-relaxed text-ivory-muted">
              Use a header row with phone, name and any custom columns. Include country codes. Only the first worksheet is read.
            </p>
            <button type="button" className={primary + ' mt-5'} disabled={busy} onClick={() => fileInput.current?.click()}>
              {busy ? <Loader2 size={16} className="animate-spin" /> : <Upload size={16} />}{busy ? 'Reading file…' : 'Choose file'}
            </button>
            <p className="mt-3 text-xs text-ivory-muted">XLSX, XLS or UTF-8 CSV · 5 MB · 10,000 contacts</p>
            <label className="mt-3 inline-flex min-h-11 items-center gap-2 text-xs"><input type="checkbox" checked={local} disabled={busy}
              onChange={e => setLocal(e.target.checked)} />Use +91 for 10-digit Indian mobile numbers</label>
          </div>
        ) : !batch ? <p role="status">Loading contacts…</p> : (
          <>
            {/* Compact Step Summary on mobile/390px, full 3-step cards on tablet/desktop */}
            <div className="sm:hidden rounded-xl border border-bronze bg-canvas-overlay px-3.5 py-2.5 text-sm">
              <span className="font-semibold text-ivory">
                {draft
                  ? valid > 0
                    ? personal
                      ? 'Step 2 of 3 · Review contacts & prepare for Review'
                      : 'Step 2 of 3 · Review contacts & prepare queue'
                    : 'Step 1 of 3 · Fix invalid/missing contacts'
                  : personal
                    ? 'Step 3 of 3 · Review decisions (0 auto-sends)'
                    : 'Step 3 of 3 · Batch status'}
              </span>
            </div>
            <ol
              aria-label="Bulk message workflow steps"
              className="hidden sm:grid sm:grid-cols-3 gap-2.5 text-xs"
            >
              <li className={`rounded-xl border p-3 ${draft ? 'border-brand-500/50 bg-brand-100/45' : 'border-bronze bg-canvas-overlay'}`}>
                <span className="font-bold text-ivory block">1. Prepare &amp; Check Rows</span>
                <span className="text-ivory-muted mt-0.5 block">
                  Review valid, duplicate, and invalid numbers. Saving sends 0 messages.
                </span>
              </li>
              <li className={`rounded-xl border p-3 ${draft && valid > 0 ? 'border-brand-500/50 bg-brand-100/45' : 'border-bronze bg-canvas-overlay'}`}>
                <span className="font-bold text-ivory block">2. Personalize &amp; Opt-In</span>
                <span className="text-ivory-muted mt-0.5 block">
                  Write your message or template and confirm recipient opt-in.
                </span>
              </li>
              <li className={`rounded-xl border p-3 ${!draft ? 'border-success-600/45 bg-success-100/55' : 'border-bronze bg-canvas-overlay'}`}>
                <span className="font-bold text-ivory block">
                  3. {personal ? 'Stage for Individual Review' : 'Queue Campaign Delivery'}
                </span>
                <span className="text-ivory-muted mt-0.5 block">
                  {personal
                    ? 'Drafts wait in Review messages — nothing sends until approved.'
                    : 'Only valid opted-in contacts are queued.'}
                </span>
              </li>
            </ol>

            <div className="space-y-3 rounded-2xl border border-bronze bg-canvas-overlay p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="text-xs font-bold uppercase tracking-wider text-brand-800 block">
                    Stage 1 · File Preparation
                  </span>
                  <h3 className="min-w-0 break-all font-semibold text-base text-ivory">{batch.filename} · {total.toLocaleString()} rows</h3>
                </div>
                <div className="flex flex-wrap gap-2">
                  {!draft && <span role="status" className="self-center text-xs font-semibold text-brand-800">{batch.state === 'complete' ? completeSummary : statusLabel(batch.state)}</span>}
                  {batch.state === 'running' && <button className={button} disabled={busy} onClick={() => void change('pause')}><Pause size={14} />Pause</button>}
                  {batch.state === 'paused' && <button className={button} disabled={busy || !ready} onClick={() => void change('resume')}><Play size={14} />Resume</button>}
                  <button className={button} disabled={busy} onClick={() => void download()}><Download size={14} />Export CSV</button>
                </div>
              </div>
              {batch.reason && <p role="status" className="text-sm text-ivory-muted">{batch.reason}</p>}
              {batch.state === 'preview' && valid > 0 && <div className="flex flex-wrap items-center gap-3 rounded-xl border border-bronze-faint bg-canvas-soft p-3">
                <button className={button + ' font-semibold'} disabled={busy || !!loadError} onClick={() => void change('import')}>
                  Save {valid} {valid === 1 ? 'contact' : 'contacts'} only (no sends)
                </button>
                <span className="text-xs text-ivory-muted">Preparation only: saves valid contact details without queueing or sending any WhatsApp message.</span>
              </div>}
              {(batch.created + batch.existing > 0) && <p role="status" className="text-sm font-medium">
                {batch.created} added · {batch.existing} matched existing contacts · {counts.duplicate || 0} duplicate · {counts.invalid || 0} invalid
                {batch.state === 'imported' && ' · Preparation complete — 0 messages sent'}
              </p>}
              {!!counts.review ? (
                <button className={primary} onClick={onReview}>Open Review messages ({counts.review})</button>
              ) : !draft && ((counts.rejected || 0) > 0 || (counts.cancelled || 0) > 0) ? (
                <button type="button" className={button} onClick={onReview}>View review decisions</button>
              ) : null}
              {batch.state === 'preview' && <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs">
                <label className="max-w-full font-medium text-ivory">Phone column
                  <select className={field + ' mt-1'} value={batch.phone_column} disabled={busy || !currentFile.current}
                    onChange={e => currentFile.current && void upload(currentFile.current, e.target.value, batch.local_india)}>
                    {!batch.phone_column && <option value="" disabled>Choose the phone column</option>}
                    {batch.headers.map(h => <option key={h}>{h}</option>)}
                  </select>
                </label>
                <label className="inline-flex min-h-11 items-center gap-2 font-medium text-ivory"><input type="checkbox" checked={batch.local_india}
                  disabled={busy || !currentFile.current} onChange={e => currentFile.current && void upload(currentFile.current, batch.phone_column, e.target.checked)} />
                  Use +91 for 10-digit Indian mobile numbers</label>
                {!currentFile.current && <p className="text-ivory-muted">Upload the file again to change column settings.</p>}
              </div>}
              <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by status">
                {['', ...statuses].map(s => <button key={s} className={button + (filter === s ? ' bg-canvas-raised font-semibold ring-1 ring-brand-500' : '')}
                  aria-pressed={filter === s} onClick={() => { setOffset(0); setFilter(s); }}>
                  {s ? statusLabel(s) : 'All'} ({s === 'no_reply' ? batch.no_reply : s ? counts[s] || 0 : total})
                </button>)}
              </div>
              {!draft && (
                <p className="text-xs text-ivory-muted">
                  {sentLikeCount > 0 || pendingCount > 0 || reviewCount > 0
                    ? 'Updates every 3 seconds. Sent means accepted by WhatsApp. Delivery and read confirmations depend on receipts.'
                    : '0 messages were sent from this batch (rejected and opted-out rows are closed and will not retry).'}
                </p>
              )}
            </div>
            {draft && !valid && <p role="status" className="text-sm font-medium text-warning-700 rounded-xl border border-warning-600/35 bg-warning-100/70 p-3">
              {batch.phone_column ? 'No valid contacts found. Check the phone column, country codes, or row errors below, then re-upload.'
                : 'Select the column that contains recipients’ WhatsApp numbers before saving or sending.'}
            </p>}
            {draft && valid > 0 && (
              <div className="space-y-3 rounded-2xl border border-bronze bg-canvas-overlay p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="text-xs font-bold uppercase tracking-wider text-brand-800 block">
                      Stage 2 &amp; 3 · Personalize, Confirm Opt-In &amp; {personal ? 'Prepare for Review' : 'Queue'}
                    </span>
                    <label htmlFor="batch-pattern" className="font-semibold text-base text-ivory">{tpl ? 'Template body variables' : 'Personalized message'}</label>
                  </div>
                  {connection?.transport !== 'wa_web_bridge' &&
                    <select className={field + ' sm:max-w-64'} aria-label="Message type" disabled={busy} value={tpl}
                      onChange={e => { setTpl(e.target.value); setPattern(''); }}>
                      <option value="">Text message</option>
                      {approved.map(t => <option key={t.name+t.language} value={t.name+'/'+t.language}>{t.name} ({t.language})</option>)}
                    </select>}
                </div>
                <p className="text-xs leading-relaxed text-ivory-muted">{tpl ? 'Select columns in the approved body parameter order. Leave empty for a template without variables.'
                  : connection?.transport === 'wa_web_bridge' ? 'Insert spreadsheet columns to personalize messages. Preparing moves only valid opted-in contacts into Review messages for manual one-by-one approval — no messages send automatically.' : 'For Meta outreach outside the reply window, select an approved template.'}</p>
                <textarea id="batch-pattern" rows={2} className={field} maxLength={4096} value={pattern} disabled={busy}
                  placeholder={tpl ? '{{name}} {{city}}' : 'Hi {{name}}, …'} onChange={e => setPattern(e.target.value)} />
                <div className="flex flex-wrap gap-1.5">
                  {batch.headers.map(h => <button key={h} type="button" disabled={busy} className={button + ' max-w-full break-all bg-canvas-soft'}
                    onClick={() => setPattern(old => old + (old && !old.endsWith(' ') ? ' ' : '') + '{{' + h + '}}')}>{'{{' + h + '}}'}</button>)}
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-bronze-faint bg-canvas-soft p-3">
                  <label className="inline-flex min-h-11 items-center gap-2 text-xs font-medium text-ivory cursor-pointer"><input type="checkbox" checked={consent} disabled={busy}
                    onChange={e => setConsent(e.target.checked)} className="h-4 w-4 accent-brand-600" />I confirm these recipients opted in to WhatsApp messages (duplicate/invalid rows remain excluded).</label>
                  <button className={primary} disabled={busy || !!loadError || !ready || !consent || (!tpl && !pattern.trim())} onClick={() => void change('start')}>
                    <Send size={15} />{busy ? 'Please wait…' : personal ? `Prepare ${valid} for review (no auto-send)` : `Queue ${valid} ${valid === 1 ? 'message' : 'messages'}`}
                  </button>
                </div>
              </div>
            )}
            <div className="overflow-hidden rounded-2xl border border-bronze bg-canvas-overlay">
              {/* Mobile / compact (< 768px including 390px and 512px) stacked contact cards — zero clipped columns */}
              <div className="md:hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-bronze-faint bg-canvas-soft px-3.5 py-2.5 text-sm text-ivory-muted">
                  <span className="font-semibold text-ivory">
                    Contacts ({batch.rows.length} shown)
                  </span>
                  <span className="text-xs font-medium text-brand-800">
                    All {4 + batch.headers.length} fields expanded · 0 clipped
                  </span>
                </div>
                <div className="divide-y divide-bronze-faint">
                  {batch.rows.map((row) => (
                    <article key={row.row_number} className="space-y-3 p-4 text-sm">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="text-xs font-semibold tabular-nums text-ivory-muted">
                            Row {row.row_number}
                          </span>
                          <span className="font-mono text-sm font-semibold tabular-nums text-ivory">
                            {row.phone || '—'}
                          </span>
                        </div>
                        <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${statusBadgeClass(row.status)}`}>
                          {statusLabel(row.status)}
                        </span>
                      </div>

                      {row.error && (
                        <p
                          className={`rounded-lg border px-3 py-2 text-sm font-medium whitespace-normal break-words ${
                            row.status === 'duplicate'
                              ? 'border-warning-500/35 bg-warning-100/75 text-warning-700'
                              : 'border-danger-500/35 bg-danger-100/75 text-danger-700'
                          }`}
                        >
                          {row.error}
                        </p>
                      )}

                      <div className="rounded-lg border border-bronze-faint bg-canvas-soft px-3 py-2.5 space-y-1">
                        <span className="block text-xs font-semibold text-ivory-muted">
                          {draft ? 'Message Preview' : 'Message'}
                        </span>
                        <p className="whitespace-pre-wrap break-words text-sm text-ivory">
                          {['invalid', 'duplicate'].includes(row.status) ? (
                            <span className="text-ivory-muted">Excluded from sending</span>
                          ) : (
                            ((batch.template || tpl.split('/')[0]) + ' ' + preview(batch.pattern ?? pattern, row)).trim() || '—'
                          )}
                        </p>
                      </div>

                      {batch.headers.length > 0 && (
                        <dl className="grid grid-cols-2 gap-2 pt-0.5 text-sm">
                          {batch.headers.map((h) => (
                            <div key={h} className="min-w-0 rounded-lg bg-canvas-soft/60 px-3 py-2">
                              <dt className="text-xs font-medium text-ivory-muted truncate">{h}</dt>
                              <dd className="mt-0.5 font-medium text-ivory break-words">{row.fields[h] || '—'}</dd>
                            </div>
                          ))}
                        </dl>
                      )}

                      {row.no_reply && (
                        <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-sm text-ivory-muted">
                          <span>No reply yet</span>
                          {batch.personal && (
                            <button className={button} disabled={busy} onClick={() => void followUp(row)}>
                              Draft follow-up
                            </button>
                          )}
                        </div>
                      )}
                    </article>
                  ))}
                </div>
                {!matched && <p className="p-4 text-sm text-ivory-muted">No contacts match this filter.</p>}
              </div>

              {/* Desktop & Tablet (>= 768px) table with explicit horizontal scroll cue */}
              <div className="hidden md:block">
                {tableScrollCue.hasOverflow && (
                  <div
                    role="region"
                    aria-label="Table column scroll controls"
                    className="flex flex-wrap items-center justify-between gap-2 border-b border-bronze-faint bg-canvas-soft px-3.5 py-2 text-xs text-ivory-muted"
                  >
                    <span>
                      {4 + batch.headers.length} columns —{' '}
                      <strong className="text-ivory">
                        {tableScrollCue.canRight
                          ? 'scroll right for more columns'
                          : 'scroll left to return to first columns'}
                      </strong>
                    </span>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        aria-label="Scroll table left"
                        disabled={!tableScrollCue.canLeft}
                        onClick={() => scrollTableBy(-240)}
                        className={button + ' py-1 px-2.5'}
                      >
                        <ChevronLeft size={14} />
                        Left
                      </button>
                      <button
                        type="button"
                        aria-label="Scroll table right"
                        disabled={!tableScrollCue.canRight}
                        onClick={() => scrollTableBy(240)}
                        className={button + ' py-1 px-2.5'}
                      >
                        Right
                        <ChevronRight size={14} />
                      </button>
                    </div>
                  </div>
                )}
                <div className="relative">
                  <div
                    ref={tableScrollRef}
                    onScroll={updateTableScrollCue}
                    className="overflow-x-auto"
                    tabIndex={0}
                    role="region"
                    aria-label="Contacts and delivery"
                  >
                    <table className="w-full text-left text-sm leading-relaxed">
                      <thead className="bg-canvas-soft text-xs uppercase tracking-wider text-ivory-muted"><tr>
                        {['Row', 'WhatsApp number', 'Row Status & Reason', draft ? 'Message Preview' : 'Message', ...batch.headers].map((h,i) =>
                          <th className="whitespace-nowrap px-3.5 py-3 font-semibold" scope="col" key={i}>{h}</th>)}
                      </tr></thead>
                      <tbody>{batch.rows.map(row => <tr key={row.row_number} className="border-t border-bronze-faint align-top hover:bg-canvas-soft/40">
                        <td className="px-3.5 py-3 tabular-nums font-medium text-ivory-muted">{row.row_number}</td>
                        <td className="whitespace-nowrap px-3.5 py-3 font-mono text-ivory">{row.phone || '—'}</td>
                        <td className="min-w-[10.5rem] px-3.5 py-3 space-y-1.5">
                          <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${statusBadgeClass(row.status)}`}>
                            {statusLabel(row.status)}
                          </span>
                          {row.no_reply && <div className="text-xs text-ivory-muted">No reply yet
                            {batch.personal && <button className={button + ' mt-2'} disabled={busy} onClick={() => void followUp(row)}>Draft follow-up</button>}
                          </div>}
                          {row.error && (
                            <p className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium whitespace-normal break-words ${
                              row.status === 'duplicate'
                                ? 'border-warning-500/35 bg-warning-100/75 text-warning-700'
                                : 'border-danger-500/35 bg-danger-100/75 text-danger-700'
                            }`}>
                              {row.error}
                            </p>
                          )}
                        </td>
                        <td className="min-w-[10.5rem] max-w-sm whitespace-pre-wrap break-words px-3.5 py-3 text-ivory">
                          {['invalid','duplicate'].includes(row.status) ? <span className="text-ivory-muted">Excluded from sending</span> : ((batch.template || tpl.split('/')[0]) + ' ' + preview(batch.pattern ?? pattern, row)).trim() || '—'}
                        </td>
                        {batch.headers.map(h => <td className="min-w-24 max-w-52 whitespace-normal break-words px-3.5 py-3 text-ivory-muted" key={h}>{row.fields[h] || '—'}</td>)}
                      </tr>)}</tbody>
                    </table>
                    {!matched && <p className="p-4 text-sm text-ivory-muted">No contacts match this filter.</p>}
                  </div>
                  {tableScrollCue.hasOverflow && tableScrollCue.canRight && (
                    <div
                      aria-hidden="true"
                      className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-canvas-overlay to-transparent"
                    />
                  )}
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-bronze-faint px-3 py-2 text-xs">
                <span>{matched ? offset+1 : 0}–{Math.min(offset+pageSize, matched)} of {matched}</span>
                <div className="flex gap-2">
                  <button className={button} disabled={!offset} onClick={() => setOffset(n => n-pageSize)}>Previous</button>
                  <button className={button} disabled={offset+pageSize >= matched} onClick={() => setOffset(n => n+pageSize)}>Next</button>
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
