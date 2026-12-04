import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Activity, ArrowLeft, ArrowRight, Check, Clock3, Copy, Download, Mail, MessageSquare, Play, Plus, RefreshCw, Send, Sparkles } from 'lucide-react';
import { Button, DataTable, EmptyState, ErrorState, Field, Loading, Metric, PageHeading, StatusPill } from '../components/UI.jsx';
import { useToast } from '../contexts/ToastContext.jsx';
import { api, errorMessage } from '../services/api.js';
import { useRemote } from '../hooks/useRemote.js';

const questions = ['Which leads have the highest score?', 'How many leads are in each CRM stage?', 'Which leads are marked qualified?'];
const channelIcon = { email: Mail, linkedin: MessageSquare, whatsapp: MessageSquare };

export function PipelinePage() {
  const { data: info, loading: infoLoading, error: infoError, reload } = useRemote(api.pipelineInfo);
  const [form, setForm] = useState({ industry: 'Programming Coaching', city: 'Indore', limit: 5, csv_path: 'data/sample_leads.csv' });
  const [busy, setBusy] = useState(false); const [error, setError] = useState(''); const [results, setResults] = useState(null); const notify = useToast();
  const change = (key) => (event) => setForm((value) => ({ ...value, [key]: event.target.value }));
  const run = async (event) => { event.preventDefault(); setBusy(true); setError(''); setResults(null); try { const result = await api.runPipeline({ ...form, limit: Number(form.limit) }); setResults(result.results); notify(`Pipeline finished for ${result.results.length} leads.`); } catch (reason) { setError(errorMessage(reason)); } finally { setBusy(false); } };
  return <>
    <PageHeading eyebrow="DISCOVERY · ENRICHMENT · CRM" title="Run pipeline" description="Discover up to 100 businesses, then run each through the ten sequential research and qualification stages." />
    {infoError && <ErrorState error={infoError} retry={reload} />}
    <div className="run-layout"><section className="panel"><div className="panel-heading"><div><h2>New pipeline run</h2><p className="muted">The configured lead source is <strong>{info?.source || 'loading'}</strong>.</p></div><Play size={18} /></div><div className="panel-body"><form className="form-stack" onSubmit={run}>
      <Field label="Industry"><input className="input" required maxLength={120} value={form.industry} onChange={change('industry')} /></Field>
      <Field label="City"><input className="input" required maxLength={120} value={form.city} onChange={change('city')} /></Field>
      {info?.source === 'csv' && <Field label="CSV file path" hint="Pipeline CSV files must be inside the project data directory. CSV import from the dashboard does not run AI."><input className="input" required value={form.csv_path} onChange={change('csv_path')} /></Field>}
      <Field label="Lead limit" hint="Between 1 and 100. Each lead makes multiple model requests."><input className="input" type="number" min="1" max="100" required value={form.limit} onChange={change('limit')} /></Field>
      {error && <div role="alert" className="notice notice-error">{error}</div>}
      {busy && <div className="notice notice-info"><span className="loading-inline"><span className="spin-dot" /> The backend processes leads sequentially. For live stage progress and elapsed times, watch the backend terminal. Keep this page open until the run finishes.</span></div>}
      <Button disabled={busy || infoLoading}><Play size={15} />{busy ? 'Processing leads…' : 'Start pipeline run'}</Button>
      <p className="field-hint">CSV upload and import are available on the Dashboard. Pipeline source selection is controlled by backend configuration.</p>
    </form></div></section>
    <section className="panel"><div className="panel-heading"><div><h2>Pipeline stages</h2><p className="muted">Sequential stages for each discovered lead.</p></div><span className="badge-count">{info?.stages?.length ?? '—'}/10</span></div><div className="panel-body"><div className="stage-list">{(info?.stages || []).map((stage, index) => <div className="stage-row" key={stage}><span className="stage-number">{String(index + 1).padStart(2, '0')}</span><span>{stage}</span><StatusPill tone="neutral">Sequential</StatusPill></div>)}</div></div></section></div>
    {results && <section className="panel section-spacer"><div className="panel-heading"><h2>Run results</h2><StatusPill tone="info">{results.length} processed</StatusPill></div><DataTable columns={[{ key: 'name', label: 'Business' }, { key: 'score', label: 'Score', render: (row) => row.score ?? 'Unscored' }, { key: 'errors', label: 'Errors', render: (row) => row.errors?.length ? <span className="tone-red">{row.errors.join('; ')}</span> : <StatusPill tone="qualified">None</StatusPill> }]} rows={results} /></section>}
  </>;
}

export function AskPage() {
  const [question, setQuestion] = useState(''); const [answer, setAnswer] = useState(''); const [history, setHistory] = useState([]); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const ask = async (value = question) => { if (!value.trim()) return; setQuestion(value); setError(''); setBusy(true); try { const result = await api.ask(value.trim()); setAnswer(result.answer); setHistory((previous) => [{ question: result.question, answer: result.answer, time: new Date().toLocaleTimeString() }, ...previous].slice(0, 8)); } catch (reason) { setError(errorMessage(reason)); } finally { setBusy(false); } };
  return <>
    <PageHeading eyebrow="READ-ONLY CRM ASSISTANT" title="Ask your CRM" description="Ask in natural language. The backend constrains generated SQL to read-only queries against CRM leads." />
    <div className="two-column"><section className="panel"><div className="panel-heading"><div><h2>Ask a question</h2><p className="muted">Answers use records in your private workspace.</p></div><Sparkles size={18} /></div><div className="panel-body"><form onSubmit={(event) => { event.preventDefault(); ask(); }} className="form-stack"><Field label="Question"><textarea className="textarea query-box" minLength="3" maxLength="500" required value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Which leads have the highest score?" /></Field>{error && <div className="notice notice-error">{error}</div>}<div className="footer-actions"><Button disabled={busy}>{busy ? 'Querying CRM…' : <><Send size={14} /> Ask CRM</>}</Button></div></form>
      <div className="suggestion-row">{questions.map((item) => <button key={item} className="suggestion-chip" onClick={() => ask(item)} disabled={busy}>{item}</button>)}</div>
      {answer && <div className="answer-panel"><div className="answer-heading"><strong>Answer</strong><button className="icon-button" title="Copy answer" onClick={() => navigator.clipboard.writeText(answer)}><Copy size={14} /></button></div><p className="answer-text">{answer}</p></div>}
      <div className="callout section-spacer">Generated SQL preview is not returned by the existing backend API. The assistant answer is real; this UI does not fabricate a query preview.</div>
    </div></section><aside className="panel"><div className="panel-heading"><h2>Recent questions</h2><span className="badge-count">{history.length}</span></div><div className="panel-body">{history.length ? history.map((item, index) => <button className="history-item" key={`${item.time}-${index}`} onClick={() => { setQuestion(item.question); setAnswer(item.answer); }}><span>{item.question}</span><small>{item.time}</small></button>) : <p className="no-data">Your questions from this page session will appear here. History is not stored by the backend.</p>}</div></aside></div>
  </>;
}

export function CampaignsPage() {
  const [search, setSearch] = useState(''); const [selected, setSelected] = useState([]); const [name, setName] = useState(''); const [channel, setChannel] = useState('email'); const [busy, setBusy] = useState(false); const [error, setError] = useState(''); const navigate = useNavigate();
  const { data, loading, error: loadError, reload } = useRemote(() => api.campaigns(search), search);
  const notify = useToast();
  const toggleLead = (id) => setSelected((previous) => previous.includes(id) ? previous.filter((item) => item !== id) : previous.length < 100 ? [...previous, id] : previous);
  const create = async (event) => { event.preventDefault(); setBusy(true); setError(''); try { const result = await api.createCampaign({ name, channel, lead_ids: selected }); navigate(`/campaigns/${result.id}`); } catch (reason) { setError(errorMessage(reason)); } finally { setBusy(false); } };
  const campaigns = data?.campaigns || []; const leads = data?.leads || [];
  const columns = [
    { key: 'select', label: '', render: (lead) => <input type="checkbox" aria-label={`Select ${lead.business_name}`} checked={selected.includes(lead.id)} onChange={() => toggleLead(lead.id)} /> },
    { key: 'business_name', label: 'Business', render: (lead) => <><strong>{lead.business_name}</strong><div className="subline">{lead.industry} · {lead.city}</div></> },
    { key: 'lead_score', label: 'Score', render: (lead) => lead.lead_score ?? '—' },
    { key: 'crm_stage', label: 'CRM stage', render: (lead) => <StatusPill>{lead.crm_stage}</StatusPill> },
  ];
  return <>
    <PageHeading eyebrow="MANUAL OUTREACH WORKSPACE" title="Campaigns" description="Create personalized drafts, review them, and record any contact manually. No messages are sent automatically." />
    {loadError && <ErrorState error={loadError} retry={reload} />}
    <div className="campaign-layout"><section className="panel"><div className="panel-heading"><div><h2>Create a campaign</h2><p className="muted">Select between 1 and 100 leads to prepare drafts.</p></div><Plus size={18} /></div><div className="panel-body"><form className="form-stack" onSubmit={create}><div className="form-grid"><Field label="Campaign name"><input className="input" required minLength="2" maxLength="120" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. North region outreach" /></Field><Field label="Draft channel"><select className="select" value={channel} onChange={(e) => setChannel(e.target.value)}><option value="email">Email</option><option value="linkedin">LinkedIn</option><option value="whatsapp">WhatsApp</option></select></Field></div><div className="toolbar campaign-lead-tools"><strong>Choose leads <span className="badge-count">{selected.length}</span></strong><input className="input input-search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search leads" /></div>{loading ? <Loading label="Loading leads" /> : <DataTable columns={columns} rows={leads} empty="Import or discover leads before creating a campaign." />}{error && <div className="notice notice-error">{error}</div>}<div className="footer-actions"><Button disabled={busy || selected.length < 1}>{busy ? 'Preparing drafts…' : <>Create campaign <ArrowRight size={14} /></>}</Button></div></form></div></section>
    <aside className="panel"><div className="panel-heading"><h2>Saved campaigns</h2><span className="badge-count">{campaigns.length}</span></div>{loading ? <Loading /> : campaigns.length ? <div className="campaign-list">{campaigns.map((campaign) => { const Icon = channelIcon[campaign.channel] || Mail; return <Link className="campaign-row" to={`/campaigns/${campaign.id}`} key={campaign.id}><span className="campaign-icon"><Icon size={16} /></span><span className="campaign-name"><strong>{campaign.name}</strong><small>{campaign.channel} · {campaign.lead_count} leads · {new Date(campaign.created_at).toLocaleDateString()}</small></span><StatusPill>{campaign.status}</StatusPill><ArrowRight size={14} /></Link>; })}</div> : <EmptyState title="No campaigns yet" detail="Campaigns appear here after you prepare the first set of drafts." />}</aside></div>
  </>;
}

export function CampaignDetailPage() {
  const { campaignId } = useParams(); const notify = useToast(); const { data, loading, error, reload } = useRemote(() => api.campaign(campaignId), campaignId);
  const [spend, setSpend] = useState(null); const [saving, setSaving] = useState('');
  if (loading) return <Loading label="Loading campaign drafts" />;
  if (error) return <ErrorState error={error} retry={reload} />;
  const campaign = data.campaign;
  const runAction = async (key, action, success) => { setSaving(key); try { const result = await action(); notify(typeof success === 'function' ? success(result) : success); reload(); } catch (reason) { notify(errorMessage(reason), 'error'); } finally { setSaving(''); } };
  const changeDraft = (lead, field, value) => { const node = document.querySelector(`[data-draft="${lead.lead_id}"]`); if (!node) return; node.dataset[field] = value; };
  const saveDraft = (lead, status) => {
    const node = document.querySelector(`[data-draft="${lead.lead_id}"]`);
    const subject = node?.dataset.subject ?? lead.subject ?? '';
    const message = node?.dataset.message ?? lead.message ?? '';
    return runAction(`${lead.lead_id}-${status}`, () => api.updateDraft(campaign.id, lead.lead_id, { subject: subject || undefined, message, status }), (result) => result.status !== status ? 'Edits saved as a draft. Review and approve the unchanged draft to continue.' : `Draft ${result.status}.`);
  };
  const saveSpend = (event) => { event.preventDefault(); const amount = Number(spend ?? campaign.spend); runAction('spend', () => api.setCampaignSpend(campaign.id, amount), 'Campaign spend saved.'); };
  return <>
    <PageHeading eyebrow={`${campaign.channel.toUpperCase()} · DRAFT CAMPAIGN`} title={campaign.name} description={`${campaign.leads?.length || 0} prepared leads · Drafts require human review and manual sending.`} actions={<Link className="button button-secondary" to="/campaigns"><ArrowLeft size={14} /> Back to campaigns</Link>} />
    <div className="callout section-spacer">LeadScout-AI does not send emails, LinkedIn messages or WhatsApp messages automatically. Approve drafts, copy them, and log any manual contact below.</div>
    <section className="panel section-spacer"><div className="panel-body inline-form"><div><strong>Campaign spend</strong><p className="muted">Actual spend entered by you.</p></div><form className="inline-form spend-form" onSubmit={saveSpend}><Field label="Spend"><input className="input" type="number" min="0" step="0.01" required value={spend ?? campaign.spend} onChange={(e) => setSpend(e.target.value)} /></Field><Button variant="secondary" disabled={saving === 'spend'}>Save spend</Button></form></div></section>
    {(campaign.leads || []).map((lead) => <section className="panel campaign-draft" key={lead.lead_id}><div className="panel-heading"><div><p className="eyebrow">{lead.industry || 'BUSINESS'} · {lead.city || 'Location unknown'}</p><h2><Link to={`/leads/${lead.lead_id}`}>{lead.business_name}</Link></h2></div><StatusPill tone={lead.status}>{lead.status}</StatusPill></div><div className="panel-body">
      {campaign.channel === 'email' && <p className="muted">{lead.email ? `To: ${lead.email}` : 'No email is saved; verify a contact before sending.'}</p>}
      <div className="form-stack" data-draft={lead.lead_id} data-subject={lead.subject || ''} data-message={lead.message || ''}>
        {campaign.channel === 'email' && <Field label="Subject"><input className="input" defaultValue={lead.subject || ''} maxLength={240} onChange={(e) => changeDraft(lead, 'subject', e.target.value)} /></Field>}
        <Field label="Message"><textarea className="textarea" rows={7} minLength={10} maxLength={10000} defaultValue={lead.message} onChange={(e) => changeDraft(lead, 'message', e.target.value)} /></Field>
      </div>
      <div className="draft-actions"><Button variant="secondary" disabled={saving === `${lead.lead_id}-draft`} onClick={() => saveDraft(lead, 'draft')}>Save draft</Button><Button disabled={saving === `${lead.lead_id}-approved`} onClick={() => saveDraft(lead, 'approved')}><Check size={14} /> Approve</Button><Button variant="danger" disabled={saving === `${lead.lead_id}-rejected`} onClick={() => saveDraft(lead, 'rejected')}>Reject</Button>{lead.status === 'approved' && <Button variant="secondary" onClick={() => runAction(`contact-${lead.lead_id}`, () => api.markContacted(campaign.id, lead.lead_id), 'Manual contact logged.')}>Log contacted</Button>}</div>
      <h3 className="section-spacer">Follow-up sequence · send manually</h3>{(lead.followups || []).map((followup, index) => <details className="followup" key={`${followup.day}-${index}`}><summary>Day {followup.day} · {followup.status} · Due {followup.due_at}</summary><p className="answer-text">{followup.message}</p><div className="inline-form"><select className="select" defaultValue={followup.status} id={`follow-${lead.lead_id}-${index}`}><option value="draft">Draft</option><option value="sent">Sent manually</option><option value="skipped">Skipped</option></select><Button variant="secondary" disabled={saving === `follow-${lead.lead_id}-${index}`} onClick={() => { const status = document.getElementById(`follow-${lead.lead_id}-${index}`).value; runAction(`follow-${lead.lead_id}-${index}`, () => api.updateFollowup(campaign.id, lead.lead_id, index, status), 'Follow-up status updated.'); }}>Update status</Button></div></details>)}</div></section>)}
  </>;
}

export function AnalyticsPage() {
  const notify = useToast(); const { data, loading, error, reload } = useRemote(api.analytics);
  const [outcomes, setOutcomes] = useState({}); const [training, setTraining] = useState(false);
  if (loading) return <Loading label="Loading outcome and spend metrics" />;
  if (error) return <ErrorState error={error} retry={reload} />;
  const analytics = data.analytics || {}; const leadRows = data.leads || []; const recorded = data.outcomes || {};
  const saveOutcome = async (lead) => { const value = outcomes[lead.id] || {}; try { await api.setOutcome(lead.id, { outcome: value.outcome || recorded[lead.id]?.outcome || 'open', revenue: Number(value.revenue ?? recorded[lead.id]?.revenue ?? 0), notes: value.notes ?? recorded[lead.id]?.notes ?? '' }); notify('Lead outcome saved.'); reload(); } catch (reason) { notify(errorMessage(reason), 'error'); } };
  const train = async () => { setTraining(true); try { const result = await api.trainAdaptive(); notify(result.message || result.status || 'Adaptive model training finished.'); reload(); } catch (reason) { notify(errorMessage(reason), 'error'); } finally { setTraining(false); } };
  const outcomeStats = analytics.outcomes || {};
  return <>
    <PageHeading eyebrow="OUTCOMES · COST · PIPELINE" title="Analytics" description="Track manually recorded outcomes, revenue and campaign spend. Metrics are descriptive, not causal attribution." actions={<Button variant="secondary" onClick={train} disabled={training}><RefreshCw size={14} />{training ? 'Training…' : 'Train adaptive score'}</Button>} />
    <section className="metric-grid"><Metric label="Won revenue" value={Number(outcomeStats.revenue || 0).toLocaleString()} /><Metric label="Won" value={outcomeStats.won || 0} tone="green" /><Metric label="Lost" value={outcomeStats.lost || 0} tone="orange" /><Metric label="Campaign spend" value={Number(analytics.total_spend || 0).toLocaleString()} tone="blue" /><Metric label="ROI" value={analytics.roi_percent == null ? '—' : `${Number(analytics.roi_percent).toFixed(1)}%`} note="Based on manual data" /></section>
    <section className="panel"><div className="panel-heading"><div><h2>Lead outcomes</h2><p className="muted">Record won/lost results and revenue manually.</p></div></div><DataTable columns={[{ key: 'business_name', label: 'Business', render: (lead) => <><strong>{lead.business_name}</strong><div className="subline">{lead.industry} · {lead.city}</div></> }, { key: 'lead_score', label: 'Score' }, { key: 'outcome', label: 'Outcome', render: (lead) => <select className="select table-select" value={outcomes[lead.id]?.outcome ?? recorded[lead.id]?.outcome ?? 'open'} onChange={(e) => setOutcomes((prev) => ({ ...prev, [lead.id]: { ...prev[lead.id], outcome: e.target.value } }))}><option value="open">Open</option><option value="won">Won</option><option value="lost">Lost</option></select> }, { key: 'revenue', label: 'Revenue', render: (lead) => <input className="input table-input" type="number" min="0" step="0.01" value={outcomes[lead.id]?.revenue ?? recorded[lead.id]?.revenue ?? 0} onChange={(e) => setOutcomes((prev) => ({ ...prev, [lead.id]: { ...prev[lead.id], revenue: e.target.value } }))} /> }, { key: 'save', label: '', render: (lead) => <Button variant="secondary" onClick={() => saveOutcome(lead)}>Save</Button> }]} rows={leadRows} empty="Import or discover leads to start recording outcomes." /></section>
    <section className="panel section-spacer"><div className="panel-heading"><div><h2>Campaign performance</h2><p className="muted">Revenue is not automatically attributed to a campaign.</p></div></div><DataTable columns={[{ key: 'name', label: 'Campaign' }, { key: 'channel', label: 'Channel' }, { key: 'leads', label: 'Leads' }, { key: 'contacted', label: 'Contacted manually' }, { key: 'spend', label: 'Spend', render: (row) => Number(row.spend || 0).toLocaleString() }, { key: 'revenue', label: 'Workspace won revenue', render: (row) => Number(row.revenue || 0).toLocaleString() }]} rows={analytics.campaigns || []} empty="No campaign data has been recorded." /></section>
    <section className="panel section-spacer"><div className="panel-heading"><div><h2>Recent pipeline runs</h2><p className="muted">Token and cost values depend on provider-reported usage and configured prices.</p></div></div><DataTable columns={[{ key: 'started_at', label: 'Started', render: (row) => row.started_at ? new Date(row.started_at).toLocaleString() : '—' }, { key: 'provider', label: 'Provider' }, { key: 'leads_processed', label: 'Processed' }, { key: 'leads_failed', label: 'Failed' }, { key: 'llm_calls', label: 'LLM calls' }, { key: 'input_tokens', label: 'Input tokens' }, { key: 'output_tokens', label: 'Output tokens' }, { key: 'cost_usd', label: 'Estimated cost', render: (row) => row.cost_usd == null ? 'Not configured' : `$${Number(row.cost_usd).toFixed(4)}` }]} rows={analytics.runs || []} empty="Run the research pipeline to record usage metrics." /></section>
    <div className="callout section-spacer">Campaign ROI is based on entered campaign spend and recorded revenue. The backend does not attribute revenue to individual campaigns. Adaptive scoring requires at least six manually labeled examples with both outcomes.</div>
  </>;
}