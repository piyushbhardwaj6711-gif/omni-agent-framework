import {useEffect, useState} from 'react';
import {api} from '../../services/api';
import Card from '../../shared/components/Card';

type Doc = {id:string;filename:string;status:string;passages:string[]};
type Listing = {id:string;project_name:string;doc_id:string;status:string;[key:string]:string|number|null};
const field='rounded-xl border border-bronze bg-canvas p-2 w-full text-sm text-ivory';
const button='rounded-xl border border-bronze px-3 py-2 text-sm font-semibold disabled:opacity-50';
const approve=button+' bg-brand-500 text-ink';
const numeric=['bhk','carpet_area_sqft','price_lakhs'];
type Alerts = {phone:string;email:string};
export default function Sources(){
  const [docs,setDocs]=useState<Doc[]>([]);
  const [rows,setRows]=useState<Listing[]>([]);
  const [busy,setBusy]=useState(false);
  const [alerts,setAlerts]=useState<Alerts>({phone:'',email:''});
  const [status,setStatus]=useState('');
  const [revision,refresh]=useState(0);
  useEffect(()=>{
    let live=true;
    Promise.all([api.knowledge<Doc[]>('docs'),api.knowledge<Listing[]>('properties'),api.knowledge<Alerts>('alerts')])
      .then(([d,r,a])=>{if(live){setDocs(d);setRows(r);if(!revision)setAlerts(a)}})
      .catch(()=>{if(live)setStatus('Could not load sources. Refresh to try again.')});
    return ()=>{live=false};
  },[revision]);
  async function save(path:string, message:string, data?:File|object, method='POST'){
    if(busy)return;
    setBusy(true);setStatus('Working…');
    try{
      await api.knowledge(path,{method,body:data instanceof File?data:JSON.stringify(data)});
      setStatus(message);refresh(x=>x+1);
    }catch(e){setStatus(e instanceof Error?e.message:'Unable to save changes.')}
    finally{setBusy(false)}
  }
  return <Card><div className="space-y-5 text-sm">
    <h2 className="text-lg font-semibold">Brochures and inventory</h2>
    <p>Upload a PDF, JPG, PNG, CSV or text file up to 15 MB. Gemini may process the file. Only approve details that customers can see.</p>
    <input type="file" className={field} aria-label="Upload business document" disabled={busy}
      accept=".pdf,.png,.jpg,.jpeg,.csv,.txt" onChange={e=>{
        const file=e.target.files?.[0];e.target.value='';
        if(file) void save('upload?filename='+encodeURIComponent(file.name),'Draft ready. Check the extracted text and listings separately.',file);
      }}/>
    <p role="status" className="font-medium break-words">{status}</p>
    {docs.map(doc=><details key={doc.id} className="rounded-xl border border-bronze p-3">
      <summary className="cursor-pointer font-medium break-words">{doc.filename} · {doc.passages.length} passages · {rows.filter(r=>r.doc_id===doc.id).length} listings</summary>
      {!!doc.passages.length && <div className="my-3 space-y-2">
        <div className="max-h-72 overflow-auto whitespace-pre-wrap break-words">{doc.passages.join('\n\n')}</div>
        {doc.status==='verified'?<strong>Text verified</strong>:<button disabled={busy} className={approve}
          onClick={()=>void save('docs/'+doc.id+'/verify','Text verified for customer answers.')}>I reviewed this text · Publish</button>}
        <p>Remove and re-upload inaccurate text. Listing edits only change inventory.</p>
      </div>}
      {rows.filter(r=>r.doc_id===doc.id).map(r=><form key={r.id+revision} className="my-4 space-y-3 border-t border-bronze pt-3" onSubmit={e=>{
        e.preventDefault();
        const changes:Record<string,unknown>={};
        new FormData(e.currentTarget).forEach((val,k)=>{ changes[k]=val===''?null:numeric.includes(k)?Number(val):val });
        void save('properties/'+r.id,'Updated. Verify the revised listing before quoting it.',changes,'PATCH');
      }}>
        <h3 className="font-semibold">{r.project_name} · {r.status==='verified'?'Verified':'Draft'}</h3>
        <div className="grid gap-3 sm:grid-cols-2">
          {Object.keys(r).filter(k=>!['id','status','doc_id'].includes(k)).map(k=><label key={k} className="capitalize">{k.replace(/_/g,' ')}
            <input name={k} className={field} type={numeric.includes(k)?'number':'text'} step="any" defaultValue={r[k]??''}
              onChange={e=>{const verify=e.currentTarget.form?.querySelector<HTMLButtonElement>('[data-verify]');if(verify)verify.disabled=true}}/>
          </label>)}
        </div>
        <div className="flex flex-wrap gap-2"><button className={button} disabled={busy}>Save edits as draft</button>
        {r.status!=='verified' && <button type="button" disabled={busy} data-verify className={approve}
          onClick={()=>void save('properties/verify','Listing verified.',{ids:[r.id]})}>Verify saved listing</button>}</div>
      </form>)}
      <button className={button+' mt-3 text-danger-700'} disabled={busy} onClick={()=>{
        if(window.confirm('Remove this document and all its listings?'))void save('docs/'+doc.id,'Document removed.',undefined,'DELETE')
      }}>Remove document</button>
    </details>)}
    <h2 className="text-lg font-semibold">When a customer needs you</h2>
    <p>Receive the customer’s details and latest message on your private WhatsApp number, with email as a backup. Use only destinations authorised to receive customer information.</p>
    <label className="block">Alert phone with country code<input className={field} type="tel" value={alerts.phone} onChange={e=>setAlerts({...alerts,phone:e.target.value})}/></label>
    <label className="block">Alert email<input className={field} type="email" value={alerts.email} onChange={e=>setAlerts({...alerts,email:e.target.value})}/></label>
    <button className={button} disabled={busy} onClick={()=>void save('alerts','Alert settings saved.',alerts,'PUT')}>Save alert settings</button>
  </div></Card>
}
