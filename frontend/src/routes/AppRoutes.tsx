import { Route, Routes } from 'react-router-dom'
import {
  BarChart3,
  Bell,
  FileText,
  LayoutDashboard,
  Map,
  MapPin,
  Search,
  ClipboardCheck,
  User,
  Users,
  Settings,
  ShieldCheck,
  Sparkles,
  Activity,
  ShieldAlert,
} from 'lucide-react'
import { LandingPage } from '../pages/LandingPage'
import { AuthLayout } from '../layouts/AuthLayout'
import { LoginPage } from '../pages/auth/LoginPage'
import { RegisterPage } from '../pages/auth/RegisterPage'
import { ForgotPasswordPage } from '../pages/auth/ForgotPasswordPage'
import { ResetPasswordPage } from '../pages/auth/ResetPasswordPage'
import { ProtectedRoute } from '../components/ProtectedRoute'
import { DashboardLayout } from '../layouts/DashboardLayout'
import { CitizenDashboard } from '../pages/CitizenDashboard'
import { AuthorityDashboard } from '../pages/AuthorityDashboard'
import { DashboardPlaceholder } from '../pages/DashboardPlaceholder'
import { ProfilePage } from '../pages/ProfilePage'
import { AdminDashboard } from '../pages/AdminDashboard'
import { SubmitComplaintPage } from '../pages/complaints/SubmitComplaintPage'
import { MyReportsPage } from '../pages/complaints/MyReportsPage'
import { ComplaintDetailPage } from '../pages/complaints/ComplaintDetailPage'
import { ReportManagementPage } from '../pages/complaints/ReportManagementPage'
import { AuthorityAiInsightsPage } from '../pages/AuthorityAiInsightsPage'
import { AdminAiMonitoringPage } from '../pages/AdminAiMonitoringPage'
import { RiskDiscoveriesPage } from '../pages/RiskDiscoveriesPage'
import { AuthorityInvestigationsPage } from '../pages/AuthorityInvestigationsPage'
import { CitizenInvestigationsPage } from '../pages/CitizenInvestigationsPage'
import { AdminInvestigationMonitoringPage } from '../pages/AdminInvestigationMonitoringPage'
import { RiskMapPage } from '../pages/RiskMapPage'
import { RecommendationsPage } from '../pages/RecommendationsPage'
import { AnalyticsPage } from '../pages/AnalyticsPage'
import { NotificationsPage } from '../pages/NotificationsPage'
import { AdminCitizensPage } from '../pages/AdminCitizensPage'
import { AdminAuthorityManagementPage } from '../pages/AdminAuthorityManagementPage'

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route element={<AuthLayout />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/login/:role" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
      </Route>

      <Route element={<ProtectedRoute role="citizen" />}>
        <Route
          element={
            <DashboardLayout
              basePath="citizen"
              title="Citizen Dashboard"
              items={[
                { label: 'Overview', href: '/citizen/dashboard', icon: LayoutDashboard },
                { label: 'Submit a Report', href: '/citizen/reports/new', icon: FileText },
                { label: 'My Reports', href: '/citizen/reports', icon: Search },
                { label: 'Risk Discoveries', href: '/citizen/risks', icon: ShieldAlert },
                { label: 'Investigations', href: '/citizen/investigations', icon: Map },
                { label: 'Notifications', href: '/citizen/notifications', icon: Bell },
                { label: 'Profile', href: '/citizen/profile', icon: User },
              ]}
            />
          }
        >
          <Route path="/citizen/dashboard" element={<CitizenDashboard />} />
          <Route path="/citizen/reports/new" element={<SubmitComplaintPage />} />
          <Route path="/citizen/reports" element={<MyReportsPage />} />
          <Route path="/citizen/reports/:complaintId" element={<ComplaintDetailPage role="citizen" />} />
          <Route path="/citizen/risks" element={<RiskDiscoveriesPage role="citizen" />} />
          <Route path="/citizen/investigations" element={<CitizenInvestigationsPage />} />
          <Route path="/citizen/notifications" element={<NotificationsPage role="citizen" />} />
          <Route path="/citizen/profile" element={<ProfilePage />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute role="authority" />}>
        <Route
          element={
            <DashboardLayout
              basePath="authority"
              title="Authority Dashboard"
              items={[
                { label: 'Overview', href: '/authority/dashboard', icon: LayoutDashboard },
                { label: 'Report Management', href: '/authority/reports', icon: FileText },
                { label: 'AI Insights', href: '/authority/ai', icon: Sparkles },
                { label: 'Risk Discoveries', href: '/authority/risks', icon: ShieldAlert },
                { label: 'Risk Investigations', href: '/authority/investigations', icon: Search },
                { label: 'Notifications', href: '/authority/notifications', icon: Bell },
                { label: 'Risk Map', href: '/authority/map', icon: Map },
                { label: 'Recommendations', href: '/authority/recommendations', icon: ClipboardCheck },
                { label: 'Analytics & Reports', href: '/authority/analytics', icon: BarChart3 },
                { label: 'Profile', href: '/authority/profile', icon: User },
              ]}
            />
          }
        >
          <Route path="/authority/dashboard" element={<AuthorityDashboard />} />
          <Route path="/authority/reports" element={<ReportManagementPage role="authority" />} />
          <Route path="/authority/reports/:complaintId" element={<ComplaintDetailPage role="authority" />} />
          <Route path="/authority/ai" element={<AuthorityAiInsightsPage />} />
          <Route path="/authority/risks" element={<RiskDiscoveriesPage role="authority" />} />
          <Route path="/authority/investigations" element={<AuthorityInvestigationsPage />} />
          <Route path="/authority/notifications" element={<NotificationsPage role="authority" />} />
          <Route path="/authority/map" element={<RiskMapPage role="authority" />} />
          <Route path="/authority/recommendations" element={<RecommendationsPage role="authority" />} />
          <Route path="/authority/analytics" element={<AnalyticsPage role="authority" />} />
          <Route path="/authority/profile" element={<ProfilePage />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute role="admin" />}>
          <Route
            element={
              <DashboardLayout
                basePath="admin"
                title="Admin Dashboard"
                items={[
                  { label: 'Overview', href: '/admin/dashboard', icon: LayoutDashboard },
                  { label: 'Citizen Management', href: '/admin/citizens', icon: Users },
                  { label: 'Authority Management', href: '/admin/authorities', icon: ShieldCheck },
                  { label: 'Report Management', href: '/admin/reports', icon: FileText },
                  { label: 'AI Monitoring', href: '/admin/ai', icon: Activity },
                  { label: 'Investigation Monitoring', href: '/admin/investigations', icon: Search },
                  { label: 'Risk Management', href: '/admin/risk', icon: Map },
                  { label: 'Risk Map', href: '/admin/map', icon: MapPin },
                  { label: 'Recommendations', href: '/admin/recommendations', icon: ClipboardCheck },
                  { label: 'Analytics & Reports', href: '/admin/analytics', icon: BarChart3 },
                  { label: 'System Settings', href: '/admin/settings', icon: Settings },
                  { label: 'Profile', href: '/admin/profile', icon: User },
                ]}
              />
            }
          >
            <Route path="/admin/dashboard" element={<AdminDashboard />} />
            <Route path="/admin/citizens" element={<AdminCitizensPage />} />
            <Route path="/admin/authorities" element={<AdminAuthorityManagementPage />} />
            <Route path="/admin/reports" element={<ReportManagementPage role="admin" />} />
            <Route path="/admin/reports/:complaintId" element={<ComplaintDetailPage role="admin" />} />
            <Route path="/admin/ai" element={<AdminAiMonitoringPage />} />
            <Route
              path="/admin/investigations"
              element={<AdminInvestigationMonitoringPage />}
            />
            <Route path="/admin/risk" element={<RiskDiscoveriesPage role="admin" />} />
            <Route path="/admin/map" element={<RiskMapPage role="admin" />} />
            <Route path="/admin/recommendations" element={<RecommendationsPage role="admin" />} />
            <Route path="/admin/analytics" element={<AnalyticsPage role="admin" />} />
            <Route path="/admin/settings" element={<DashboardPlaceholder title="System Settings" />} />
            <Route path="/admin/profile" element={<ProfilePage />} />
          </Route>
      </Route>

      <Route path="*" element={<LandingPage />} />
    </Routes>
  )
}
