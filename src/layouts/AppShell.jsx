import { useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { Activity, BarChart3, BriefcaseBusiness, Building2, ChevronDown, CircleHelp, FlaskConical, Gauge, Lightbulb, LogOut, Menu, Radar, Search, Settings, Signal, Users, X } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext.jsx';
import { useToast } from '../contexts/ToastContext.jsx';

const groups = [
  { title: 'Workspace', links: [{ to: '/', label: 'Dashboard', icon: Gauge }, { to: '/pipeline', label: 'Run pipeline', icon: Activity }, { to: '/leads', label: 'Leads', icon: Building2 }, { to: '/ask', label: 'Ask CRM', icon: CircleHelp }] },
  { title: 'Engage', links: [{ to: '/campaigns', label: 'Campaigns', icon: BriefcaseBusiness }, { to: '/analytics', label: 'Analytics', icon: BarChart3 }] },
  { title: 'Intelligence', links: [{ to: '/signals', label: 'Market signals', icon: Signal }, { to: '/opportunities', label: 'Opportunities', icon: Lightbulb }, { to: '/research', label: 'Research planner', icon: Search }, { to: '/network', label: 'Company network', icon: Users }, { to: '/monitoring', label: 'Monitoring', icon: Radar }] },
  { title: 'System', links: [{ to: '/evaluation', label: 'Evaluation', icon: FlaskConical }, { to: '/settings', label: 'Settings', icon: Settings }] },
];

export function AppShell() {
  const [open, setOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const { user, logout } = useAuth();
  const notify = useToast();
  const navigate = useNavigate();
  const signOut = async () => {
    try { await logout(); navigate('/login'); }
    catch (error) { notify(error.response?.data?.detail || 'Sign out failed.', 'error'); }
  };
  const initials = (user?.email || 'U').slice(0, 1).toUpperCase();
  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-wrap"><button className="icon-button mobile-menu" aria-label="Toggle navigation" onClick={() => setOpen(!open)}>{open ? <X size={19} /> : <Menu size={19} />}</button><NavLink to="/" className="brand"><span className="brand-icon"><Radar size={19} /></span><span>LeadScout<span className="brand-ai">-AI</span></span></NavLink></div>
        <nav className="top-links" aria-label="Main navigation">{groups.map((group) => <div className="nav-group" key={group.title}><span>{group.title}<ChevronDown size={13} /></span><div className="nav-dropdown">{group.links.map(({ to, label, icon: Icon }) => <NavLink key={to} to={to} end={to === '/'}><Icon size={16} />{label}</NavLink>)}</div></div>)}</nav>
        <div className="profile-area"><span className="top-status"><i /> Local workspace</span><div className="profile-menu"><button className="profile-trigger" onClick={() => setProfileOpen(!profileOpen)} aria-expanded={profileOpen}><span className="avatar">{initials}</span><span className="profile-email">{user?.email}</span><ChevronDown size={14} /></button>{profileOpen && <div className="profile-dropdown"><NavLink to="/settings" onClick={() => setProfileOpen(false)}>Profile &amp; workspace</NavLink><button onClick={signOut}><LogOut size={15} />Sign out</button></div>}</div></div>
      </header>
      <div className={`mobile-nav ${open ? 'mobile-nav-open' : ''}`}>{groups.flatMap((group) => group.links).map(({ to, label, icon: Icon }) => <NavLink key={to} to={to} end={to === '/'} onClick={() => setOpen(false)}><Icon size={17} />{label}</NavLink>)}</div>
      <div className="utility-bar"><span>Evidence-led prospecting <b>·</b> Personal workspace</span><div><NavLink to="/ask"><CircleHelp size={15} /> Ask CRM</NavLink><NavLink to="/pipeline" className="utility-primary"><Activity size={15} /> Run pipeline</NavLink></div></div>
      <main className="page-container"><Outlet /></main>
      <footer className="app-footer"><span>LeadScout-AI</span><span>Local workspace · Human-reviewed outreach</span></footer>
    </div>
  );
}

export function AuthLayout({ children }) {
  return <main className="auth-page"><section className="auth-content">{children}</section></main>;
}