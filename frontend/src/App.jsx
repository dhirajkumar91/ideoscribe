import { BrowserRouter, Navigate, Routes, Route } from 'react-router-dom'

import AuthProvider from './auth/AuthProvider'
import { AdminHomeRedirect, GuestOnly, RequireAdmin, RequireAuth, WaitForAuth } from './auth/RouteGuards'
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

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          {/* Public: sign in / sign up (signed-in users are sent home) */}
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

          {/* User workspace. The search page is open to guests (like ChatGPT):
              they can search, but nothing is saved. Saved chats, the
              analysis tools and projects need an account. */}
          <Route element={<WaitForAuth />}>
            <Route element={<UserLayout />}>
              <Route element={<AdminHomeRedirect />}>
                <Route path="/" element={<SearchWorkspace />} />
              </Route>
              <Route element={<RequireAuth />}>
                {/* A saved search opened from Recents */}
                <Route path="/research/:sessionId" element={<SearchWorkspace />} />
                <Route path="/paper-analysis" element={<PaperAnalysis />} />
                <Route path="/paper-gap-analyzer" element={<PaperGapAnalyzer />} />
                <Route path="/cross-paper-analysis" element={<CrossPaperAnalysis />} />
                <Route path="/assistant/:conversationId?" element={<ProjectWorkspace />} />
                <Route path="/projects/:projectId" element={<ProjectWorkspace />} />
              </Route>
            </Route>
          </Route>

          {/* Admin workspace: admins only */}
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
