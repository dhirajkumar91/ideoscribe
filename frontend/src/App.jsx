import { BrowserRouter, Navigate, Routes, Route } from 'react-router-dom'

import AuthProvider from './auth/AuthProvider'
import { GuestOnly, RequireAdmin, RequireAuth, SearchRouteGuard, WaitForAuth } from './auth/RouteGuards'
import Login from './pages/Login'
import Register from './pages/Register'
import EmailSignIn from './pages/EmailSignIn'
import ForgotPassword from './pages/ForgotPassword'
import SharedChat from './pages/SharedChat'
import SearchWorkspace from './pages/SearchWorkspace'
import ResearchDiscovery from './pages/ResearchDiscovery'
import Documents from './pages/Documents'
import Users from './pages/Users'
import AdminLayout from './layouts/AdminLayout'
import UserLayout from './layouts/UserLayout'
import PaperAnalysis from './pages/PaperAnalysis'
import PaperGapAnalyzer from './pages/PaperGapAnalyzer'
import CrossPaperAnalysis from './pages/CrossPaperAnalysis'
import ProjectWorkspace from './pages/ProjectWorkspace'
import ExperimentDashboard from './components/experiments/ExperimentDashboard'
import EvaluationDashboard from './components/evaluation/EvaluationDashboard'
import ManuscriptDashboard from './components/manuscript/ManuscriptDashboard'
import GapDevelopmentWorkspace from './components/development/GapDevelopmentWorkspace'

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route element={<GuestOnly />}>
            <Route path="/login" element={<Login />} />
            <Route path="/register" element={<Register />} />
            <Route path="/login/email" element={<EmailSignIn />} />
            <Route path="/forgot-password" element={<ForgotPassword />} />
          </Route>

          {/* Public, read-only shared chats */}
          <Route element={<WaitForAuth />}>
            <Route path="/share/:token" element={<SharedChat />} />
          </Route>

          {/* User workspace: home page + shared tools are accessible to guests;
              saved chats and account-scoped routes require signing in. */}
          <Route element={<WaitForAuth />}>
            <Route element={<UserLayout />}>
              {/* The search home and saved chats share one guard, so a new chat
                  keeps its page (and the answer being written) when it moves
                  to /research/:sessionId. */}
              <Route element={<SearchRouteGuard />}>
                <Route path="/" element={<SearchWorkspace />} />
                <Route path="/research/:sessionId" element={<SearchWorkspace />} />
              </Route>
              <Route element={<RequireAuth />}>
                <Route path="/paper-analysis" element={<PaperAnalysis />} />
                <Route path="/paper-gap-analyzer" element={<PaperGapAnalyzer />} />
                <Route path="/cross-paper-analysis" element={<CrossPaperAnalysis />} />
                <Route path="/assistant/:conversationId?" element={<ProjectWorkspace />} />
                <Route path="/projects/:projectId" element={<ProjectWorkspace />} />
                <Route path="/projects/:projectId/development/:workspaceId?" element={<GapDevelopmentWorkspace />} />
                <Route path="/projects/:projectId/experiments" element={<ExperimentDashboard />} />
                <Route path="/projects/:projectId/evaluations" element={<EvaluationDashboard />} />
                <Route path="/projects/:projectId/manuscripts" element={<ManuscriptDashboard />} />
              </Route>
            </Route>
          </Route>

          {/* Admin workspace */}
          <Route element={<RequireAdmin />}>
            <Route path="/admin" element={<AdminLayout />}>
              {/* No separate dashboard: Documents is the admin home */}
              <Route index element={<Navigate to="documents" replace />} />
              <Route path="discovery" element={<ResearchDiscovery />} />
              <Route path="documents" element={<Documents />} />
              <Route path="users" element={<Users />} />
            </Route>
          </Route>

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  )
}

export default App
