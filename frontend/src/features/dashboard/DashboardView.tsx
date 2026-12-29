import { useEffect, useState } from 'react';
import { api } from '../../services/api';
import Card from '../../shared/components/Card';

type Report = {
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
  useEffect(()=>{
    let active=true;
    api.salesReport<Report>().then(data=>{if(active){setReport(data);setError(false)}})
      .catch(()=>{if(active)setError(true)});
    return ()=>{active=false};
  },[refresh]);
  return <section className="mx-auto max-w-6xl space-y-5 p-4 sm:p-7 text-ivory">
    <div className="flex items-center justify-between"><h1 className="text-2xl font-bold">Analytics</h1>
      <button className="rounded-xl border border-bronze px-4 py-2" onClick={()=>update(refresh+1)}>Refresh</button></div>
    {error ? <p role="alert">Couldn’t load this workspace. Try refreshing.</p> : !report ? <p>Loading…</p> : <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{[
        ['New today · IST',report.leads_today],['All leads',report.total_leads],['Needs you',report.pending_handoffs],
        ['Visit requests',report.site_visits_requested],['Hot',report.hot_leads],['Warm',report.warm_leads],['Cold',report.cold_leads],
        ['Avg. first response',report.avg_first_response_ms==null?'—':(report.avg_first_response_ms/1000).toFixed(1)+' s'],
      ].map(([name,value])=><Card key={String(name)}><p className="text-sm text-ivory-muted">{name}</p>
        <p className="mt-2 text-3xl font-bold tabular-nums">{value}</p></Card>)}</div>
      <Card><h2 className="font-semibold">Recorded outcomes</h2>
        <p className="mt-2">Won {report.outcomes.won || 0} · Lost {report.outcomes.lost || 0}</p></Card>
      <div className="grid gap-4 md:grid-cols-2"><Card><h2 className="mb-3 font-semibold">Priority leads</h2>
        {!report.top_leads.length && <p>No active leads yet.</p>}
        {report.top_leads.slice(0,6).map(l=><div key={l.id} className="flex justify-between border-t border-bronze-faint py-3 gap-3">
          <span className="truncate">{l.customer_name}</span><span>{l.temperature} · {l.score}</span></div>)}</Card>
        <Card><h2 className="mb-3 font-semibold">Recent conversations</h2>
        {!report.recent_activities.length && <p>Activity will appear after a customer messages you.</p>}
        {report.recent_activities.map(a=><div className="flex flex-wrap justify-between py-2 gap-2" key={a.id}>
          <span className="capitalize">{a.action.toLowerCase().replace(/_/g,' ')}</span>
          <time className="text-xs text-ivory-muted">{new Date(a.timestamp).toLocaleString()}</time></div>)}</Card></div>
    </>}
  </section>
}
