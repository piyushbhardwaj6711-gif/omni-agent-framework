import { useEffect, useState } from 'react';
import { BookOpenCheck, FileUp, Plus } from 'lucide-react';
import { api } from '../../services/api';
import Card from '../../shared/components/Card';

type Passage = { question: string; answer: string; locator: string };
type Draft = Passage & { approved: boolean };
type Published = Passage & { source: string; expires_at: string; active: boolean; semantic: boolean };
type Trial = { answer: string; evidence: { source?: string; locator?: string; method: string } };
const input = 'w-full min-w-0 mt-1 rounded-xl border border-bronze bg-canvas px-3 py-2 text-sm text-ivory focus:ring-2 focus:ring-brand-500';
const secondary = 'inline-flex items-center justify-center gap-2 rounded-xl border border-bronze px-3 py-2 text-sm font-medium hover:bg-canvas disabled:opacity-50';
const primary = 'rounded-xl bg-brand-500 px-4 py-2 text-sm font-semibold text-ink disabled:opacity-50';
const message = (e: unknown) => e instanceof Error ? e.message : 'Please try again.';
const blank = { question: '', answer: '', locator: '', approved: false };
const defaultDate = () => new Date(Date.now() + 30 * 86400000).toISOString().slice(0, 10);

export default function KnowledgeCard() {
  const [rows, setRows] = useState<Published[]>([]);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [source, setSource] = useState('');
  const [expiry, setExpiry] = useState(defaultDate);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');
  const [trial, setTrial] = useState<Trial>();
  const approved = drafts.filter(d => d.approved);
  const active = rows.filter(r => r.active).length;

  useEffect(() => {
    let current = true;
    api.knowledge<Published[]>('answers')
      .then(data => { if (current) setRows(data); })
      .catch(e => { if (current) setError(message(e)); })
      .finally(() => { if (current) setBusy(false); });
    return () => { current = false; };
  }, []);

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError('');
    setNotice('');
    setTrial(undefined);
    try { await action(); } catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }

  function start(entries: Passage[], label: string, edit = false) {
    setDrafts(entries.map(({ question, answer, locator }) => ({ question, answer, locator, approved: false })));
    setEditing(edit);
    setSource(label);
    setExpiry(defaultDate());
    setTrial(undefined);
    setNotice('');
    setError('');
  }

  function update(i: number, changes: Partial<Draft>) {
    setDrafts(items => items.map((d, index) => index === i ? { ...d, approved: false, ...changes } : d));
  }

  function save() {
    return run(async () => {
      const entries = approved.map(({ question, answer, locator }) => ({ question, answer, locator }));
      const body = { source, expires_at: new Date(expiry + 'T23:59:59.999').toISOString(),
        approved_for_customers: true, ...(editing ? entries[0] : { entries }) };
      const result = await api.knowledge<{ embedded: number }>(editing ? 'answers' : 'publish', {
        method: editing ? 'PUT' : 'POST', body: JSON.stringify(body),
      });
      setNotice(entries.length + ' approved. ' + (result.embedded ? 'Semantic and local search ready.' : 'Local search ready.'));
      setDrafts([]);
      setRows(await api.knowledge<Published[]>('answers'));
    });
  }

  return (
    <Card className="p-5 sm:p-6 text-sm text-ivory">
      <div className="flex items-center gap-2 font-semibold">
        <BookOpenCheck className="w-4 h-4 text-brand-700" />
        Sales knowledge
        <span className="ml-auto rounded-full bg-brand-100 px-2.5 py-1 text-xs text-brand-800">{active} active</span>
      </div>
      <p className="mt-2 text-ivory-muted">Give PONDO approved answers for chat and WhatsApp. Include project names, conditions and dates. Never add private deal limits.</p>
      <fieldset disabled={busy} className="min-w-0 mt-4 space-y-4">
        {drafts.length === 0 ? (
          <>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={secondary} onClick={() => start([blank], '')}><Plus size={16} />Add answer</button>
              <label className={secondary + ' relative cursor-pointer focus-within:ring-2 focus-within:ring-brand-500'}>
                <FileUp size={16} />Import file
                <input aria-label="Import sales knowledge" type="file" accept=".pdf,.txt,.md,.csv,.xls,.xlsx"
                  className="absolute inset-0 w-full cursor-pointer opacity-0" onChange={e => {
                    const file = e.target.files?.[0];
                    e.target.value = '';
                    if (file) void run(async () => {
                      if (file.size > 5 * 1024 * 1024) throw new Error('Choose a file up to 5 MB.');
                      const passages = await api.knowledge<Passage[]>('preview?filename=' + encodeURIComponent(file.name),
                        { method: 'POST', body: file });
                      start(passages, file.name.slice(0, 240));
                    });
                  }} />
              </label>
            </div>
            <p className="text-xs text-ivory-muted">Use searchable PDF, TXT or Markdown with one answer per paragraph, or Excel / CSV with question and answer columns. Up to 50 answers and 5 MB. Review before publishing.</p>
            {rows.length > 0 && (
              <details className="rounded-xl border border-bronze p-3">
                <summary className="cursor-pointer font-medium">Manage answers ({rows.length})</summary>
                <div className="max-h-80 overflow-y-auto divide-y divide-bronze">
                  {rows.map(r => (
                    <div key={r.question} className="space-y-1 py-3 break-words">
                      <p className="font-medium">{r.question}</p>
                      <p>{r.answer}</p>
                      <p className="text-xs text-ivory-muted">{r.source} · {r.locator && r.locator + ' · '}
                        {r.active ? (r.semantic ? 'Semantic + local' : 'Local') + ' · Expires ' + new Date(r.expires_at).toLocaleDateString() : 'Inactive'}</p>
                      <div className="flex gap-4 pt-1">
                        <button type="button" className="underline" onClick={() => start([r], r.source, true)}>{r.active ? 'Edit' : 'Review again'}</button>
                        {r.active && <button type="button" className="underline" onClick={() => {
                          if (window.confirm('Stop using this answer in future replies?')) void run(async () => {
                            await api.knowledge('answers?question=' + encodeURIComponent(r.question), { method: 'DELETE' });
                            setRows(await api.knowledge<Published[]>('answers'));
                            setNotice('Answer withdrawn.');
                          });
                        }}>Withdraw</button>}
                      </div>
                    </div>
                  ))}
                </div>
              </details>
            )}
            <form className="flex flex-wrap items-end gap-2" onSubmit={e => {
              e.preventDefault();
              void run(async () => setTrial(await api.knowledge<Trial>('ask', {
                method: 'POST', body: JSON.stringify({ question: query }),
              })));
            }}>
              <label className="flex-1 min-w-40 font-medium">Test a customer question
                <input className={input} value={query} maxLength={240} placeholder="When can I move in?" onChange={e => { setQuery(e.target.value); setTrial(undefined); }} />
              </label>
              <button className={secondary} disabled={!query.trim()}>Try answer</button>
            </form>
            <p className="text-xs text-ivory-muted">Tests only the knowledge base. No message is sent.</p>
            {trial && <div role="status" className="rounded-xl border border-bronze bg-canvas p-3 break-words">
              {trial.answer}
              <div className="mt-1 text-xs text-ivory-muted">{[trial.evidence.source, trial.evidence.locator, trial.evidence.method].filter(Boolean).join(' · ')}</div>
            </div>}
          </>
        ) : (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <label>Source name<input className={input} value={source} maxLength={240} placeholder="January rate card" onChange={e => setSource(e.target.value)} /></label>
              <label>Valid through<input className={input} type="date" value={expiry} onChange={e => setExpiry(e.target.value)} /></label>
            </div>
            <div className="max-h-[50vh] overflow-y-auto space-y-3">
              {drafts.map((d, i) => (
                <div className="space-y-2 rounded-xl border border-bronze p-3" key={i}>
                  {d.locator && <p className="text-xs text-ivory-muted">{d.locator}</p>}
                  <label className="block">Customer question<input className={input} readOnly={editing} value={d.question} maxLength={240}
                    placeholder="When is possession at Cedar?" onChange={e => update(i, { question: e.target.value })} /></label>
                  <label className="block">Answer customers will see<textarea className={input} rows={3} maxLength={800} value={d.answer}
                    onChange={e => update(i, { answer: e.target.value })} /></label>
                  <label className="flex items-start gap-2">
                    <input type="checkbox" className="mt-1" checked={d.approved} disabled={d.question.trim().length < 3 || !d.answer.trim()}
                      onChange={e => update(i, { approved: e.target.checked })} />
                    I verified this answer and approve it for customers
                  </label>
                </div>
              ))}
            </div>
            <p className="text-xs text-ivory-muted">Only checked answers are saved. If Gemini is enabled, approved text and lookup questions may be processed by Gemini.</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={primary} disabled={!source.trim() || !expiry || !approved.length} onClick={save}>
                Publish {approved.length} of {drafts.length}
              </button>
              <button type="button" className={secondary} onClick={() => start([], '')}>Cancel</button>
            </div>
          </>
        )}
      </fieldset>
      <div role="status" className="mt-2 text-xs text-ivory-muted">{busy ? 'Working…' : notice}</div>
      {error && <p role="alert" className="mt-2 break-words text-sm text-red-700">{error}</p>}
    </Card>
  );
}
