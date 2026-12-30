import { useEffect, useState } from 'react';
import { api } from '../../services/api';
import Card from '../../shared/components/Card';

type Report = {
  synthetic:boolean;
  response_performance:{days:number;target_hours:number;total:number;answered:number;unanswered:number;overdue:number;within_target:number;within_target_pct:number|null};
  leads_today:number; total_leads:number; hot_leads:number; warm_leads:number; cold_leads:number;
  pending_handoffs:number; site_visits_requested:number; avg_first_response_ms:number|null;
  outcomes:Record<string,number>;
  recent_activities:{id:string; action:string; timestamp:string}[];
  top_leads:{id:string;customer_name:string;score:number;temperature:string}[];
};

export default function DashboardView() {
  const [report,setReport] = useState<Report>();
  const [error,setError] = useState(false);
  const [refresh,update] = useState(0);
  const [loading,setLoading] = useState(true);
  const perf = report?.response_performance;
  useEffect(()=>{
    setLoading(true);
    setError(false);
    let active=true;
    api.salesReport<Report>().then(data=>{if(active){setReport(data);setError(false)}})
      .catch(()=>{if(active)setError(true)}).finally(()=>{if(active)setLoading(false)});
    return ()=>{active=false};
  },[refresh]);
  return <section className="mx-auto max-w-6xl space-y-5 p-4 sm:p-7 text-ivory">
    <div className="flex items-center justify-between"><h1 className="text-2xl font-bold">Analytics</h1>
      <button className="rounded-xl border border-bronze px-4 py-2" disabled={loading} onClick={()=>update(refresh+1)}>{loading ? "Refreshing…" : "Refresh"}</button></div>
    {error ? <p role="alert">Couldn’t load this workspace. Try refreshing.</p> : !report ? <p role="status">Loading activity…</p> : <>
      <p className="text-sm text-ivory-muted">{report.synthetic ? 'Demo · synthetic data' : 'Workspace activity'} · All time unless specified. Temperature counts cover active leads without restrictions.</p>
      {perf && <Card className="p-4 sm:p-5"><h2 className="font-semibold">First response · last {perf.days} days</h2>
        {perf.total ? <><p className="mt-2 text-xl font-bold">{perf.within_target} of {perf.total} within {perf.target_hours}h ({perf.within_target_pct}%)</p>
          <p className="my-2">{perf.answered} answered · {perf.unanswered} unanswered · {perf.overdue} overdue</p>
          <p className="text-sm text-ivory-muted">Includes every chat first received in this period, even if still waiting. Overdue means unanswered for at least {perf.target_hours}h. Wait runs to the first successful send or now.</p>
        </> : <p className="mt-2">No new inbound chats in this period.</p>}
      </Card>}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{[
        ['New today · IST',report.leads_today],['All leads',report.total_leads],['Needs you',report.pending_handoffs],
        ['Visit requests',report.site_visits_requested],['Hot',report.hot_leads],['Warm',report.warm_leads],['Cold',report.cold_leads],
        ['Avg. wait · 30 days',report.avg_first_response_ms==null?'—':report.avg_first_response_ms>=3600000
          ? (report.avg_first_response_ms/3600000).toFixed(1)+' h' : (report.avg_first_response_ms/60000).toFixed(1)+' min'],
      ].map(([name,value])=><Card key={String(name)} className="p-3 sm:p-4 [overflow-wrap:anywhere]"><p className="text-sm text-ivory-muted">{name}</p>
        <p className="mt-2 text-2xl sm:text-3xl font-bold tabular-nums">{value}</p></Card>)}</div>
      <Card className="p-4 sm:p-5"><h2 className="font-semibold">Recorded outcomes</h2>
        <p className="mt-2">Won {report.outcomes.won || 0} · Lost {report.outcomes.lost || 0}</p></Card>
      <div className="grid gap-4 md:grid-cols-2"><Card className="p-4 sm:p-5"><h2 className="mb-3 font-semibold">Priority leads</h2>
        {!report.top_leads.length && <p>No unrestricted active leads.</p>}
        {report.top_leads.slice(0,6).map(l=><div key={l.id} className="flex justify-between border-t border-bronze-faint py-3 gap-3">
          <span className="truncate">{l.customer_name}</span><span>{l.temperature} · {l.score}</span></div>)}</Card>
        <Card className="p-4 sm:p-5"><h2 className="mb-3 font-semibold">Recent conversations</h2>
        {!report.recent_activities.length && <p>Activity will appear after a customer messages you.</p>}
        {report.recent_activities.map(a=><div className="flex flex-wrap justify-between py-2 gap-2" key={a.id}>
          <span className="capitalize">{a.action.toLowerCase().replace(/_/g,' ')}</span>
          <time className="text-xs text-ivory-muted">{new Date(a.timestamp).toLocaleString()}</time></div>)}</Card></div>
    </>}
  </section>
}
