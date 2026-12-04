import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowDownToLine, ArrowLeft, ArrowRight, ArrowUpRight, FileUp, Play, Search } from 'lucide-react';
import { Button, DataTable, EmptyState, ErrorState, Field, Loading, Metric, PageHeading, StatusPill } from '../components/UI.jsx';
import { useToast } from '../contexts/ToastContext.jsx';
import { api, errorMessage, http } from '../services/api.js';
import { useRemote } from '../hooks/useRemote.js';

const stageTone = (stage) => ({ Won: 'won', Lost: 'lost', Contacted: 'contacted', Replied: 'info', 'Meeting Scheduled': 'warm' }[stage] || 'neutral');
const qualificationTone = (value) => ({ qualified: 'qualified', disqualified: 'disqualified', review: 'review' }[value] || 'neutral');

export function DashboardPage() {
  const [query, setQuery] = useState(''); const [search, setSearch] = useState(''); const [stage, setStage] = useState(''); const [sort, setSort] = useState('score_desc'); const [qualification, setQualification] = useState(''); const [page, setPage] = useState(1);
  const [uploading, setUploading] = useState(false); const notify = useToast();
  const params = { q: search, stage: stage || undefined, sort, qualification: qualification || undefined, page };
  const key = JSON.stringify(params); const { data, loading, error, reload } = useRemote(() => api.dashboard(params), key);
  useEffect(() => { setPage(1); }, [search, stage, sort, qualification]);
  const leads = data?.leads || []; const stats = data?.stats || {};
  const importFile = async (event) => {
    const file = event.target.files?.[0]; if (!file) return;
    setUploading(true); try { const result = await api.importLeads(file); notify(`Imported ${result.processed} leads.`); reload(); } catch (reason) { notify(errorMessage(reason), 'error'); } finally { setUploading(false); event.target.value = ''; }
  };
  const exportCsv = async () => {
    try { const response = await http.get('/leads/export', { params, responseType: 'blob' }); const link = document.createElement('a'); link.href = URL.createObjectURL(response.data); link.download = 'leadscout-leads.csv'; link.click(); URL.revokeObjectURL(link.href); }
    catch (reason) { notify(errorMessage(reason), 'error'); }
  };
  const columns = [
    { key: 'business_name', label: 'Business', render: (lead) => <><Link className="company-name" to={`/leads/${lead.id}`}>{lead.business_name}</Link><div className="subline">{lead.phone || lead.email || 'No direct contact saved'}</div></> },
    { key: 'industry', label: 'Company profile', render: (lead) => <>{lead.industry || 'Business'}<div className="subline">{lead.city || 'Location unknown'}{lead.company_size ? ` · ${lead.company_size}` : ''}</div></> },
    { key: 'buying_signal', label: 'Signal', render: (lead) => lead.buying_signal || <span className="quiet-meta">No signal found</span> },
    { key: 'lead_score', label: 'Fit score', render: (lead) => lead.lead_score == null ? 'Unscored' : <><span className="score">{lead.lead_score}<small>/100</small></span><div className="score-meter"><i style={{ width: `${lead.lead_score}%` }} /></div></> },
    { key: 'confidence', label: 'Confidence', render: (lead) => lead.confidence == null ? '—' : `${Math.round(lead.confidence * 100)}%` },
    { key: 'qualification_status', label: 'Qualification', render: (lead) => <StatusPill tone={qualificationTone(lead.qualification_status)}>{lead.qualification_status}</StatusPill> },
    { key: 'crm_stage', label: 'Stage', render: (lead) => <StatusPill tone={stageTone(lead.crm_stage)}>{lead.crm_stage}</StatusPill> },
    { key: 'open', label: '', render: (lead) => <Link className="row-open" to={`/leads/${lead.id}`} aria-label={`Open ${lead.business_name}`}><ArrowUpRight size={16} /></Link> },
  ];
  return <>
    <PageHeading eyebrow="LEADSCOUT · PROSPECTING INTELLIGENCE" title="CRM Dashboard" description="Prioritized businesses with evidence, deterministic fit scores, and a clear next step." actions={<><Link className="button button-secondary" to="/campaigns">Campaigns <ArrowRight size={14} /></Link><Link className="button button-primary" to="/pipeline"><Play size={14} /> Run pipeline</Link></>} />
    <section className="metric-grid" aria-label="Lead metrics"><Metric label="Total leads" value={stats.total} note="In this workspace" /><Metric label="High fit" value={stats.hot} tone="orange" note="Score 70 and above" /><Metric label="Average score" value={stats.average_score} tone="blue" note="Across saved leads" /><Metric label="Buying signals" value={stats.buying_signals} tone="amber" note="From saved research" /><Metric label="Research complete" value={stats.researched} tone="green" note="Leads with a saved score" /></section>
    <section className="panel import-strip"><div><div className="import-symbol"><FileUp size={18} /></div><div><strong>Import lead list</strong><p>CSV import adds CRM records without making AI requests.</p></div></div><label className={`button button-secondary upload-button ${uploading ? 'disabled' : ''}`}><input className="hidden" type="file" accept=".csv,text/csv" onChange={importFile} disabled={uploading} />{uploading ? 'Importing…' : 'Choose CSV'}</label><small>Required: business_name, industry, city</small></section>
    <section className="panel leads-panel"><div className="panel-heading"><div><p className="eyebrow">YOUR PROSPECTS</p><h2>Lead intelligence <span className="badge-count">{data?.total ?? '—'}</span></h2></div><form className="toolbar-right" onSubmit={(event) => { event.preventDefault(); setSearch(query.trim()); }}><label className="search-control"><Search size={15} /><input className="input input-search" aria-label="Search leads" placeholder="Search business, industry, city" value={query} onChange={(e) => setQuery(e.target.value)} /></label><Button variant="secondary">Search</Button></form></div>
      <div className="filters-form toolbar"><div className="toolbar-left"><label className="compact-field"><span>Stage</span><select className="select" value={stage} onChange={(e) => setStage(e.target.value)}><option value="">All stages</option>{(data?.stages || []).map((item) => <option key={item}>{item}</option>)}</select></label><label className="compact-field"><span>Sort</span><select className="select" value={sort} onChange={(e) => setSort(e.target.value)}><option value="score_desc">Highest score</option><option value="score_asc">Lowest score</option><option value="name">Business name</option><option value="city">City</option><option value="newest">Newest</option></select></label><label className="compact-field"><span>Qualification</span><select className="select" value={qualification} onChange={(e) => setQualification(e.target.value)}><option value="">All</option><option value="qualified">Qualified</option><option value="review">Review</option><option value="disqualified">Disqualified</option></select></label></div><Button variant="secondary" onClick={exportCsv}><ArrowDownToLine size={14} /> Export CSV</Button></div>
      {error ? <ErrorState error={error} retry={reload} /> : loading ? <Loading label="Loading leads" /> : <DataTable columns={columns} rows={leads} empty={search || stage ? 'Try another search or filter.' : 'Import a CSV or run lead discovery to start.'} />}
      {data && <div className="pagination"><span>Page {data.page} of {data.page_count}</span><div><Button variant="secondary" disabled={data.page <= 1} onClick={() => setPage((value) => value - 1)}><ArrowLeft size={13} /> Previous</Button><Button variant="secondary" disabled={data.page >= data.page_count} onClick={() => setPage((value) => value + 1)}>Next <ArrowRight size={13} /></Button></div></div>}
    </section>
  </>;
}

export function LeadDetailPage() {
  const { leadId } = useParams(); const notify = useToast();
  const { data, loading, error, reload } = useRemote(() => api.lead(leadId), leadId);
  if (loading) return <Loading label="Loading lead evidence" />;
  if (error) return <ErrorState error={error} retry={reload} />;
  const { lead, state = {}, activity = [], outcome, completeness, score_history: history = [], hypotheses = [], stages = [] } = data;
  const updateStage = async (event) => { try { await api.setLeadStage(lead.id, event.target.value); notify('CRM stage updated.'); reload(); } catch (reason) { notify(errorMessage(reason), 'error'); } };
  const score = state.lead_score || {};
  const facts = [['Industry', lead.industry], ['City', lead.city], ['Company size', lead.company_size], ['Address', lead.address], ['Phone', lead.phone], ['Email', lead.email], ['Website', lead.website], ['Source', lead.source]];
  const listSection = (title, items, render) => <section className="panel"><div className="panel-heading"><h2>{title}</h2><span className="badge-count">{items?.length || 0}</span></div><div className="panel-body">{items?.length ? items.map((item, index) => <div className="evidence-item" key={index}>{render(item)}</div>) : <p className="no-data">No saved {title.toLowerCase()}.</p>}</div></section>;
  return <>
    <PageHeading eyebrow="LEAD RECORD" title={lead.business_name} description={`${lead.industry || 'Business'} · ${lead.city || 'Location not set'}`} actions={<><Link className="button button-secondary" to="/"><ArrowLeft size={14} /> Back to leads</Link><label className="compact-field stage-picker"><span>CRM stage</span><select className="select" value={lead.crm_stage} onChange={updateStage}>{stages.map((item) => <option key={item}>{item}</option>)}</select></label></>} />
    <div className="two-column"><div className="stack">
      <section className="panel"><div className="panel-heading"><h2>Business profile</h2><StatusPill tone={qualificationTone(state.qualification?.status)}>{state.qualification?.status || 'review'}</StatusPill></div><div className="panel-body"><div className="detail-list">{facts.map(([label, value]) => <div className="detail-item" key={label}><span>{label}</span><strong>{value || 'Not recorded'}</strong></div>)}</div></div></section>
      {listSection('Research evidence', state.evidence, (item) => <><strong>{item.claim || item.source_type || 'Evidence'}</strong><p>{item.snippet || item.evidence || 'No excerpt stored.'}</p>{item.source && <a className="source-link" href={item.source} target="_blank" rel="noreferrer">{item.source}</a>}</>)}
      {listSection('Buying signals', state.buying_signals, (item) => <><strong>{item.signal || item.category}</strong><p>{item.evidence}</p></>)}
      {listSection('Website audit', Object.entries(state.audit || {}).filter(([, value]) => value && (!Array.isArray(value) || value.length)), ([key, value]) => <><strong>{key.replaceAll('_', ' ')}</strong><p>{Array.isArray(value) ? value.join(', ') : String(value)}</p></>)}
      {listSection('Competitor analysis', state.competitors, (item) => <><strong>{item.competitor_name}</strong><p>{(item.advantages_over_lead || []).join(' · ') || item.competitor_url}</p></>)}
      {listSection('Pain points', state.pain_points, (item) => <><strong>{item.issue}</strong><p>{item.evidence}</p><StatusPill tone={item.severity === 'high' ? 'lost' : item.severity === 'medium' ? 'warm' : 'neutral'}>{item.severity}</StatusPill></>)}
      {listSection('Opportunities', state.opportunities, (item) => <><strong>{item.action}</strong><p>{item.rationale}</p></>)}
      <section className="panel"><div className="panel-heading"><h2>Proposal &amp; outreach</h2></div><div className="panel-body"><h3>Proposal</h3><p className="answer-text">{state.proposal?.summary || 'No proposal saved.'}</p><h3 className="section-spacer">Outreach draft</h3><p className="answer-text">{state.outreach?.email || state.outreach?.linkedin_message || state.outreach?.whatsapp_message || 'No outreach draft saved.'}</p></div></section>
    </div><aside className="stack"><section className="panel"><div className="panel-heading"><h2>Fit score</h2><span className="score-large">{score.score ?? lead.lead_score ?? '—'}<small>/100</small></span></div><div className="panel-body"><p><StatusPill tone={String(score.category || '').toLowerCase()}>{score.category || 'Not scored'}</StatusPill> <StatusPill tone="info">{Math.round((score.confidence ?? lead.confidence ?? 0) * 100)}% confidence</StatusPill></p>{Object.entries(score.factor_breakdown || {}).map(([factor, points]) => <div className="factor-row" key={factor}><span>{factor}</span><strong>{points}</strong></div>)}</div></section>
      <section className="panel"><div className="panel-heading"><h2>Research completeness</h2><span className="score">{completeness?.percent ?? 0}%</span></div><div className="panel-body"><div className="progress-track"><i style={{ width: `${completeness?.percent || 0}%` }} /></div><ul className="plain-list">{(completeness?.gaps || []).map((gap) => <li key={gap}>{gap}</li>)}</ul></div></section>
      {listSection('Score history', history, (item) => <><strong>{item.score}/100</strong><p>{item.reason} · {item.observed_at}</p></>)}
      {listSection('Opportunity hypotheses', hypotheses, (item) => <><strong>{item.opportunity}</strong><p>{item.rationale}</p><StatusPill tone="info">{item.verdict}</StatusPill></>)}
      {listSection('Activity history', activity, (item) => <><strong>{item.field || item.event || 'Record updated'}</strong><p>{item.value || item.new_value || item.detected_at}</p></>)}
      {outcome && <section className="panel"><div className="panel-heading"><h2>Recorded outcome</h2></div><div className="panel-body"><StatusPill tone={outcome.outcome}>{outcome.outcome}</StatusPill><p className="muted section-spacer">Revenue: {outcome.revenue ?? 0}</p></div></section>}
    </aside></div>
  </>;
}