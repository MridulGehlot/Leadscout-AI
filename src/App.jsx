import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { useAuth } from './contexts/AuthContext.jsx';
import { Loading } from './components/UI.jsx';
import { AppShell, AuthLayout } from './layouts/AppShell.jsx';
import { LoginPage, RegisterPage, ForgotPasswordPage, ResetPasswordPage } from './pages/AuthPages.jsx';
import { DashboardPage, LeadDetailPage, PipelinePage, AskPage, CampaignsPage, CampaignDetailPage, AnalyticsPage, MonitoringPage, NetworkPage, SignalsPage, OpportunitiesPage, ResearchPage, EvaluationPage, SettingsPage } from './pages/Pages.jsx';

function Protected() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <Loading />;
  return user ? <Outlet /> : <Navigate to="/login" replace state={{ from: location }} />;
}

function AuthOnly({ children, allowUser = false }) {
  const { user, loading } = useAuth();
  if (loading) return <Loading />;
  return user && !allowUser ? <Navigate to="/" replace /> : <AuthLayout>{children}</AuthLayout>;
}

export default function App() {
  return <Routes>
    <Route path="/login" element={<AuthOnly><LoginPage /></AuthOnly>} />
    <Route path="/register" element={<AuthOnly><RegisterPage /></AuthOnly>} />
    <Route path="/forgot-password" element={<AuthOnly allowUser><ForgotPasswordPage /></AuthOnly>} />
    <Route path="/reset-password" element={<AuthOnly allowUser><ResetPasswordPage /></AuthOnly>} />
    <Route element={<Protected />}><Route element={<AppShell />}>
      <Route index element={<DashboardPage />} />
      <Route path="leads" element={<DashboardPage />} />
      <Route path="leads/:leadId" element={<LeadDetailPage />} />
      <Route path="pipeline" element={<PipelinePage />} />
      <Route path="ask" element={<AskPage />} />
      <Route path="campaigns" element={<CampaignsPage />} />
      <Route path="campaigns/:campaignId" element={<CampaignDetailPage />} />
      <Route path="analytics" element={<AnalyticsPage />} />
      <Route path="monitoring" element={<MonitoringPage />} />
      <Route path="network" element={<NetworkPage />} />
      <Route path="signals" element={<SignalsPage />} />
      <Route path="opportunities" element={<OpportunitiesPage />} />
      <Route path="research" element={<ResearchPage />} />
      <Route path="evaluation" element={<EvaluationPage />} />
      <Route path="settings" element={<SettingsPage />} />
    </Route></Route>
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes>;
}