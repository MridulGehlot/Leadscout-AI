import { useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, LoaderCircle, Radar } from 'lucide-react';
import { Field } from '../components/UI.jsx';
import { useAuth } from '../contexts/AuthContext.jsx';
import { errorMessage, api } from '../services/api.js';

function AuthForm({ title, description, children, onSubmit, submitLabel, error, busy, footer, hideSubmit = false }) {
  return <div className="auth-form"><div className="auth-mark"><Radar size={20} /></div><h1>{title}</h1><p>{description}</p>{error && <div role="alert" className="alert">{error}</div>}<form onSubmit={onSubmit}>{children}{!hideSubmit && <button className="button button-primary" type="submit" disabled={busy}>{busy && <LoaderCircle className="spin" size={15} />}{submitLabel}<ArrowRight size={15} /></button>}</form>{footer && <div className="auth-links">{footer}</div>}</div>;
}

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (event) => {
    event.preventDefault(); setBusy(true); setError('');
    try { await login({ email, password }); navigate(location.state?.from?.pathname || '/', { replace: true }); }
    catch (reason) { setError(errorMessage(reason)); }
    finally { setBusy(false); }
  };
  return <AuthForm title="Sign in to LeadScout-AI" description="Access your local B2B lead intelligence workspace." onSubmit={submit} submitLabel="Sign in" error={error} busy={busy} footer={<>New to LeadScout-AI? <Link to="/register">Create an account</Link></>}>
    <Field label="Email"><input className="input" type="email" autoComplete="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" /></Field>
    <Field label={<span className="label-between"><span>Password</span><Link to="/forgot-password">Forgot password?</Link></span>}><input className="input" type="password" autoComplete="current-password" required maxLength={128} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Enter your password" /></Field>
  </AuthForm>;
}

export function RegisterPage() {
  const { register } = useAuth(); const navigate = useNavigate();
  const [form, setForm] = useState({ email: '', password: '', password_confirmation: '' });
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const change = (key) => (event) => setForm((value) => ({ ...value, [key]: event.target.value }));
  const submit = async (event) => { event.preventDefault(); setError(''); setBusy(true); try { await register(form); navigate('/', { replace: true }); } catch (reason) { setError(errorMessage(reason)); } finally { setBusy(false); } };
  return <AuthForm title="Create your workspace" description="Your account gets a private local CRM workspace." onSubmit={submit} submitLabel="Create account" error={error} busy={busy} footer={<>Already registered? <Link to="/login">Sign in</Link></>}>
    <Field label="Email"><input className="input" type="email" autoComplete="email" required maxLength={254} value={form.email} onChange={change('email')} /></Field>
    <Field label="Password" hint="Use at least 12 characters."><input className="input" type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={form.password} onChange={change('password')} /></Field>
    <Field label="Confirm password"><input className="input" type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={form.password_confirmation} onChange={change('password_confirmation')} /></Field>
  </AuthForm>;
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState(''); const [error, setError] = useState(''); const [message, setMessage] = useState(''); const [busy, setBusy] = useState(false);
  const submit = async (event) => { event.preventDefault(); setError(''); setMessage(''); setBusy(true); try { setMessage((await api.auth.forgot(email)).message); } catch (reason) { setError(errorMessage(reason)); } finally { setBusy(false); } };
  return <AuthForm title="Reset your password" description="We’ll email a single-use recovery link if that address has an account." onSubmit={submit} submitLabel="Send recovery link" error={error} busy={busy} footer={<Link to="/login"><ArrowLeft size={13} /> Back to sign in</Link>}>
    {message && <div className="notice notice-success" role="status">{message}</div>}
    <Field label="Account email"><input className="input" type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
  </AuthForm>;
}

export function ResetPasswordPage() {
  const [params] = useSearchParams(); const token = params.get('token') || '';
  const [form, setForm] = useState({ token, password: '', password_confirmation: '' }); const [error, setError] = useState(''); const [done, setDone] = useState(false); const [busy, setBusy] = useState(false);
  const change = (key) => (event) => setForm((value) => ({ ...value, [key]: event.target.value }));
  const submit = async (event) => { event.preventDefault(); setError(''); setBusy(true); try { await api.auth.reset(form); setDone(true); } catch (reason) { setError(errorMessage(reason)); } finally { setBusy(false); } };
  return <AuthForm title={done ? 'Password updated' : 'Choose a new password'} description={done ? 'Your password has been changed. Sign in to continue.' : 'Reset links expire after 30 minutes and can only be used once.'} onSubmit={submit} submitLabel="Update password" error={error} busy={busy} hideSubmit={done} footer={<Link to="/login">Back to sign in</Link>}>
    {done ? <Link className="button button-secondary" to="/login">Sign in</Link> : <>
      <Field label="Reset token"><input className="input" required minLength={20} maxLength={200} value={form.token} onChange={change('token')} /></Field>
      <Field label="New password"><input className="input" type="password" required minLength={12} maxLength={128} autoComplete="new-password" value={form.password} onChange={change('password')} /></Field>
      <Field label="Confirm new password"><input className="input" type="password" required minLength={12} maxLength={128} autoComplete="new-password" value={form.password_confirmation} onChange={change('password_confirmation')} /></Field>
    </>}
  </AuthForm>;
}