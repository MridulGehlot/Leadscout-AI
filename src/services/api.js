import axios from 'axios';

const configuredBase = import.meta.env.VITE_API_BASE_URL || '/api';
const baseURL = configuredBase.replace(/\/$/, '').endsWith('/api')
  ? configuredBase.replace(/\/$/, '')
  : `${configuredBase.replace(/\/$/, '')}/api`;

export const http = axios.create({
  baseURL,
  withCredentials: true,
  headers: { Accept: 'application/json' },
  paramsSerializer: { indexes: null },
});

let csrfToken = '';

export async function fetchCsrfToken() {
  const { data } = await http.get('/auth/csrf');
  csrfToken = data.csrf_token;
  return csrfToken;
}

http.interceptors.request.use(async (config) => {
  const method = (config.method || 'get').toLowerCase();
  if (!['get', 'head', 'options'].includes(method)) {
    if (!csrfToken) await fetchCsrfToken();
    config.headers['X-CSRF-Token'] = csrfToken;
  }
  return config;
});

export function errorMessage(error) {
  return error?.response?.data?.detail || error?.response?.data?.message || error?.message || 'Something went wrong.';
}

export const api = {
  auth: {
    me: () => http.get('/auth/me').then((r) => r.data),
    login: async (payload) => {
      await fetchCsrfToken();
      const { data } = await http.post('/auth/login', payload);
      csrfToken = data.csrf_token;
      return data;
    },
    register: async (payload) => {
      await fetchCsrfToken();
      const { data } = await http.post('/auth/register', payload);
      csrfToken = data.csrf_token;
      return data;
    },
    logout: () => http.post('/auth/logout').then((r) => r.data),
    forgot: (email) => http.post('/auth/forgot-password', { email }).then((r) => r.data),
    reset: (payload) => http.post('/auth/reset-password', payload).then((r) => r.data),
  },
  dashboard: (params) => http.get('/dashboard', { params }).then((r) => r.data),
  lead: (id) => http.get(`/leads/${id}`).then((r) => r.data),
  setLeadStage: (id, stage) => http.patch(`/leads/${id}/stage`, null, { params: { stage } }).then((r) => r.data),
  importLeads: (file) => {
    const data = new FormData();
    data.append('file', file);
    return http.post('/leads/import', data).then((r) => r.data);
  },
  pipelineInfo: () => http.get('/pipeline').then((r) => r.data),
  runPipeline: (params) => http.post('/pipeline/run', null, { params }).then((r) => r.data),
  ask: (question) => http.post('/ask', null, { params: { question } }).then((r) => r.data),
  campaigns: (q = '') => http.get('/campaigns', { params: { q } }).then((r) => r.data),
  createCampaign: (payload) => http.post('/campaigns', payload).then((r) => r.data),
  campaign: (id) => http.get(`/campaigns/${id}`).then((r) => r.data),
  updateDraft: (campaignId, leadId, payload) => http.put(`/campaigns/${campaignId}/drafts/${leadId}`, payload).then((r) => r.data),
  markContacted: (campaignId, leadId) => http.post(`/campaigns/${campaignId}/contacts/${leadId}`).then((r) => r.data),
  updateFollowup: (campaignId, leadId, stepIndex, status) => http.post(`/campaigns/${campaignId}/follow-ups/${leadId}/${stepIndex}`, null, { params: { status } }).then((r) => r.data),
  setCampaignSpend: (campaignId, spend) => http.patch(`/campaigns/${campaignId}/spend`, null, { params: { spend } }).then((r) => r.data),
  analytics: () => http.get('/analytics').then((r) => r.data),
  setOutcome: (leadId, payload) => http.post(`/analytics/leads/${leadId}`, null, { params: payload }).then((r) => r.data),
  trainAdaptive: () => http.post('/analytics/adaptive/train').then((r) => r.data),
  monitoring: () => http.get('/monitoring').then((r) => r.data),
  checkMonitoring: () => http.post('/monitoring/check').then((r) => r.data),
  network: () => http.get('/network').then((r) => r.data),
  refreshNetwork: () => http.post('/network/refresh').then((r) => r.data),
  signals: () => http.get('/signals').then((r) => r.data),
  refreshSignals: () => http.post('/signals/refresh').then((r) => r.data),
  opportunities: () => http.get('/opportunities').then((r) => r.data),
  saveProductProfile: (payload) => http.post('/opportunities/profile', payload).then((r) => r.data),
  research: () => http.get('/research').then((r) => r.data),
  evaluation: () => http.get('/evaluation').then((r) => r.data),
};