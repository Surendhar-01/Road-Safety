import type { RiskLevel } from './risks'

export type RecommendationStatus =
  | 'pending_review'
  | 'approved'
  | 'rejected'
  | 'in_progress'
  | 'completed'

export type MarkerType =
  | 'risk_discovery'
  | 'complaint'
  | 'investigation'
  | 'hotspot'
  | 'evidence_needed'

export type EvidenceMarkerSubtype = 'evidence_request' | 'information_gap' | 'awaiting_evidence'

export type CsvDataset =
  | 'complaints'
  | 'risks'
  | 'investigations'
  | 'recommendations'
  | 'hotspots'

export interface IntelligenceFilterValues {
  start_date: string
  end_date: string
  location: string
  category: string
  severity: string
  investigation_status: string
}

export interface IntelligenceFilterEcho {
  start_date: string | null
  end_date: string | null
  location: string | null
  category: string | null
  severity: string | null
  investigation_status: string | null
}

export interface BreakdownItem {
  name: string
  value: number
  label?: string
}

export interface MonthlyPoint {
  month: string
  count: number
  avg_score?: number | null
}

export interface IntelligenceLabels {
  disclaimer?: string
  preliminary?: string
  no_guarantee?: string
  no_official_decision?: string
  hotspot_disclaimer?: string
  recommendation_disclaimer?: string
  [key: string]: string | undefined
}

export interface DashboardDiscoveryItem {
  id: string
  title: string
  description?: string | null
  risk_category: string | null
  risk_level: RiskLevel | null
  risk_score: number | null
  confidence?: number | null
  location_label: string | null
  latitude?: number | null
  longitude?: number | null
  discovery_status: string
  supporting_complaint_count: number
  investigation_id?: string | null
  investigation_status?: string | null
  investigation_status_label?: string | null
  created_at?: string | null
  updated_at: string | null
}

export interface DashboardInvestigationItem {
  id: string
  title: string
  investigation_status: string
  investigation_status_label?: string | null
  priority: RiskLevel
  risk_discovery_id?: string | null
  risk_discovery_title?: string | null
  location_label?: string | null
  assigned_authority_id?: string | null
  assigned_authority_name?: string | null
  has_conclusion?: boolean
  created_at?: string | null
  updated_at: string | null
}

export interface DashboardActivityActor {
  id?: string | null
  full_name?: string | null
  role?: string | null
}

export interface DashboardActivityItem {
  id: string
  source: 'investigation' | 'recommendation'
  action: string
  reason: string | null
  details: Record<string, unknown>
  investigation_id?: string | null
  actor: DashboardActivityActor | null
  created_at: string | null
}

export interface AuthorityDashboardStats {
  total_complaints: number
  total_risk_discoveries: number
  high_risk_locations: number
  critical_risk_locations: number
  pending_investigations: number
  active_investigations: number
  completed_investigations: number
  pending_evidence_requests: number
  recommendations_awaiting_review: number
}

export interface AuthorityDashboardResponse {
  generated_at: string
  stats: AuthorityDashboardStats
  recent_risk_discoveries: DashboardDiscoveryItem[]
  latest_investigation_updates: DashboardInvestigationItem[]
  high_priority_locations: DashboardDiscoveryItem[]
  recent_authority_activities: DashboardActivityItem[]
  labels: IntelligenceLabels
}

export interface AdminDashboardStats {
  total_complaints: number
  total_citizens: number
  total_authorities: number
  total_admins: number
  total_risk_discoveries: number
  geographic_hotspots: number
}

export interface AdminUnresolvedInvestigation {
  id: string
  title: string
  investigation_status: string
  priority: RiskLevel
  risk_discovery_id?: string | null
  assigned_authority_id?: string | null
  updated_at: string | null
}

export interface AdminRecommendationSummary {
  total: number
  by_status: BreakdownItem[]
  by_priority: BreakdownItem[]
  awaiting_review: number
  status_counts: Record<RecommendationStatus, number>
}

export interface AdminAiProcessingSummary {
  jobs_total: number
  jobs_by_status: Record<string, number>
  analyses_total: number
  analyses_by_status: Record<string, number>
  human_review_required: number
  failed_jobs: number
  pending_jobs: number
  processing_jobs: number
  completed_jobs: number
}

export interface AdminRecentUser {
  id: string
  full_name: string | null
  email: string | null
  role: string
  authority_approval_status: string | null
  created_at: string | null
}

export interface AdminUserManagementOverview {
  by_role: BreakdownItem[]
  authorities_by_approval: Record<string, number>
  pending_authority_approvals: number
  recent_users: AdminRecentUser[]
}

export interface AdminAuthorityActivityItem {
  actor_id: string
  actor_name: string | null
  actor_email: string | null
  actor_role: string | null
  action_count: number
  investigation_action_count: number
  recommendation_review_count: number
  last_action_at: string | null
  actions: Record<string, number>
}

export interface AdminRiskDiscoveryMonitoring {
  total: number
  by_status: BreakdownItem[]
  by_category: BreakdownItem[]
  by_risk_level: BreakdownItem[]
  recent_discoveries: Array<{
    id: string
    title: string
    risk_category: string | null
    risk_level: RiskLevel | null
    risk_score: number | null
    discovery_status: string
    location_label: string | null
    created_at: string | null
    updated_at: string | null
  }>
}

export interface AdminRecentAction {
  id: string
  investigation_id: string | null
  action: string
  reason: string | null
  details: Record<string, unknown>
  created_at: string | null
  actor: DashboardActivityActor | null
}

export interface AdminHotspotItem {
  id: string
  title: string
  geographic_area: string
  latitude: number
  longitude: number
  risk_discovery_count: number
  dominant_categories: string[]
  preliminary_risk_level: RiskLevel
  preliminary_risk_score: number
  supporting_complaint_count: number
}

export interface AdminSystemHealthOverview {
  database: string
  checked_at: string
  counts: Record<string, number>
  ai_services: {
    groq_text: string
    openai_vision: string
    groq_model: string
    openai_vision_model: string
  }
  ai_jobs: {
    pending: number
    processing: number
    failed: number
    completed: number
  }
  evidence_requests: {
    total: number
    by_status: BreakdownItem[]
  }
  evidence_submissions: {
    total: number
    by_status: BreakdownItem[]
  }
}

export interface AdminDashboardResponse {
  generated_at: string
  stats: AdminDashboardStats
  investigations: {
    total: number
    pending_review: number
    active: number
    completed: number
    rejected: number
    by_status: BreakdownItem[]
    by_priority: BreakdownItem[]
    unresolved_high_priority_count: number
    unresolved_high_priority: AdminUnresolvedInvestigation[]
  }
  recommendations: AdminRecommendationSummary
  ai_processing: AdminAiProcessingSummary
  user_management_overview: AdminUserManagementOverview
  authority_activity_monitoring: AdminAuthorityActivityItem[]
  risk_discovery_monitoring: AdminRiskDiscoveryMonitoring
  investigation_monitoring: {
    by_status: BreakdownItem[]
    by_priority: BreakdownItem[]
    unresolved_high_priority_count: number
    recent_actions: AdminRecentAction[]
  }
  geographic_hotspots: {
    count: number
    preliminary: boolean
    disclaimer: string
    items: AdminHotspotItem[]
  }
  system_health_overview: AdminSystemHealthOverview
  labels: IntelligenceLabels
  read_only: boolean
}

// ---------------------------------------------------------------------------
// Interactive risk map
// ---------------------------------------------------------------------------
export interface RiskMapMarker {
  id: string
  marker_type: MarkerType
  subtype?: EvidenceMarkerSubtype
  latitude: number
  longitude: number
  title: string | null
  risk_level?: RiskLevel | string | null
  risk_category?: string | null
  risk_score?: number | null
  confidence?: number | null
  location_label?: string | null
  updated_at?: string | null
  last_updated?: string | null
  // Risk discovery
  risk_discovery_id?: string | null
  discovery_status?: string | null
  supporting_complaint_count?: number
  investigation_id?: string | null
  investigation_status?: string | null
  investigation_status_label?: string | null
  requires_more_evidence?: boolean
  // Complaint
  complaint_id?: string | null
  category?: string | null
  severity?: string | null
  status?: string | null
  road_name?: string | null
  created_at?: string | null
  // Investigation
  priority?: RiskLevel | string | null
  assigned_authority_name?: string | null
  // Evidence needed
  evidence_request_id?: string | null
  requested_evidence_type?: string | null
  request_status?: string | null
  expires_at?: string | null
  description?: string | null
  missing_information_count?: number
  evidence_gaps_count?: number
  inspection_required?: boolean
  // Hotspot
  hotspot_id?: string | null
  geographic_area?: string | null
  risk_discovery_count?: number
  dominant_categories?: string[]
  explanation?: string | null
  preliminary?: boolean
}

export interface RiskMapCounts {
  risk_discoveries: number
  complaints: number
  investigations: number
  hotspots: number
  evidence_needed: number
  total: number
}

export interface RiskMapLayer {
  key: MarkerType
  label: string
  count: number
}

export interface RiskMapResponse {
  markers: RiskMapMarker[]
  hotspots: Hotspot[]
  counts: RiskMapCounts
  filters: IntelligenceFilterEcho
  layers: RiskMapLayer[]
  risk_level_colors: Record<string, string>
  privacy_note: string
  hotspot_disclaimer: string
  preliminary: boolean
  generated_at: string
}

// ---------------------------------------------------------------------------
// Geographic hotspots
// ---------------------------------------------------------------------------
export interface HotspotRelatedDiscovery {
  id: string
  title: string | null
  risk_category: string | null
  risk_level: RiskLevel | null
  risk_score: number | null
  discovery_status: string | null
  location_label: string | null
  investigation_id?: string | null
  investigation_status?: string | null
}

export interface HotspotEvidenceItem {
  discovery_id: string
  title: string | null
  risk_category: string | null
  risk_level: string | null
  risk_score: number | null
  location_label: string | null
  supporting_complaint_count: number
  discovery_status: string | null
  investigation_status: string | null
  has_authority_conclusion: boolean
  missing_information_count: number
  updated_at: string | null
}

export interface HotspotInvestigationFinding {
  discovery_id: string
  investigation_id: string | null
  investigation_status: string | null
  priority: string | null
  conclusion: string | null
}

export interface Hotspot {
  id: string
  title: string
  geographic_area: string
  latitude: number
  longitude: number
  risk_discovery_ids: string[]
  risk_discovery_count: number
  related_risk_discoveries: HotspotRelatedDiscovery[]
  dominant_categories: string[]
  category_counts: Record<string, number>
  compatibility_group: string
  compatibility_group_label: string
  preliminary_risk_level: RiskLevel
  preliminary_risk_score: number
  confidence: number | null
  supporting_complaint_count: number
  supporting_evidence: HotspotEvidenceItem[]
  investigation_findings: HotspotInvestigationFinding[]
  completed_investigation_count: number
  explanation: string
  pattern_explanation: string
  radius_meters: number
  earliest_discovery_at: string | null
  latest_discovery_at: string | null
  preliminary: boolean
  not_officially_confirmed: boolean
  disclaimer: string
}

export interface HotspotsResponse {
  hotspots: Hotspot[]
  count: number
  radius_meters: number
  min_samples: number
  compatibility_families: Record<string, string[]>
  preliminary: boolean
  not_officially_confirmed: boolean
  disclaimer: string
}

// ---------------------------------------------------------------------------
// Recommendations
// ---------------------------------------------------------------------------
export interface RecommendationDiscoveryRef {
  id: string
  title: string | null
  risk_category: string | null
  risk_level: RiskLevel | null
  risk_score: number | null
  discovery_status: string | null
  location_label: string | null
  latitude: number | null
  longitude: number | null
  supporting_complaint_count: number
  updated_at: string | null
}

export interface RecommendationInvestigationRef {
  id: string
  title: string | null
  investigation_status: string | null
  priority: string | null
  conclusion: string | null
}

export interface Recommendation {
  id: string
  complaint_group_id: string | null
  risk_discovery_id: string | null
  investigation_id: string | null
  recommendation_title: string
  recommendation_description: string
  supporting_evidence: Record<string, unknown>
  supporting_evidence_items: string[]
  expected_safety_benefit: string | null
  suggested_priority: RiskLevel
  confidence: number | null
  limitations: string[]
  risk_category: string | null
  recommendation_status: RecommendationStatus
  status_label: string
  review_comments: string | null
  reviewed_by: string | null
  reviewed_by_name: string | null
  reviewed_at: string | null
  modified_by: string | null
  modified_by_name: string | null
  modified_at: string | null
  model: string | null
  analyzed_at: string | null
  ai_generated: boolean
  created_at: string | null
  updated_at: string | null
  preliminary: boolean
  is_approved_government_decision: boolean
  related_risk_discovery: RecommendationDiscoveryRef | null
  related_investigation: RecommendationInvestigationRef | null
  labels: IntelligenceLabels
}

export interface RecommendationListParams {
  status?: string
  priority?: string
  category?: string
  risk_discovery_id?: string
  search?: string
  limit?: number
  offset?: number
}

export interface RecommendationListResponse {
  recommendations: Recommendation[]
  count: number
  has_more: boolean
  labels: IntelligenceLabels
}

export interface RecommendationDetailResponse {
  recommendation: Recommendation
  labels: IntelligenceLabels
}

export interface RecommendationMutationResponse {
  recommendation: Recommendation
  labels: IntelligenceLabels
}

export interface RecommendationGenerateSingleResponse {
  recommendations: Recommendation[]
  created: boolean
  already_exists?: boolean
  generated_count: number
  skipped_count?: number
  discovery_id?: string
  requested_by: string
  labels: IntelligenceLabels
}

export interface RecommendationGenerateBatchResponse {
  recommendations: Recommendation[]
  generated_count: number
  skipped_count: number
  error_count: number
  errors: Array<{ risk_discovery_id?: string; title?: string | null; error: string }>
  checked_discoveries: number
  created: boolean
  requested_by: string
  generated_at: string
  labels: IntelligenceLabels
}

export interface RecommendationStatusPayload {
  status: RecommendationStatus
  review_comments?: string
}

export interface RecommendationEditPayload {
  recommendation_title?: string
  recommendation_description?: string
  expected_safety_benefit?: string
  suggested_priority?: RiskLevel
  limitations?: string[]
  review_comments?: string
}

// ---------------------------------------------------------------------------
// Analytics
// ---------------------------------------------------------------------------
export interface AnalyticsComplaintsResponse {
  dataset: 'complaints'
  filters: IntelligenceFilterEcho
  summary: {
    total: number
    resolved: number
    under_review: number
    high_or_critical: number
  }
  by_category: BreakdownItem[]
  by_severity: BreakdownItem[]
  by_status: BreakdownItem[]
  monthly_trends: MonthlyPoint[]
  generated_at: string
}

export interface AnalyticsRisksResponse {
  dataset: 'risks'
  filters: IntelligenceFilterEcho
  summary: {
    total: number
    high_risk: number
    critical_risk: number
    authority_verified: number
    hotspot_count: number
    supporting_complaints: number
  }
  by_risk_level: BreakdownItem[]
  by_category: BreakdownItem[]
  by_status: BreakdownItem[]
  over_time: MonthlyPoint[]
  hotspot_distribution: Array<{
    name: string
    value: number
    hotspot_id: string
    preliminary_risk_level: RiskLevel
    preliminary_risk_score: number
    dominant_categories: string[]
    latitude: number
    longitude: number
  }>
  hotspots_preliminary: boolean
  hotspot_disclaimer: string
  generated_at: string
}

export interface AnalyticsInvestigationsResponse {
  dataset: 'investigations'
  filters: IntelligenceFilterEcho
  summary: {
    total: number
    pending_review: number
    active: number
    completed: number
    rejected: number
    completed_with_conclusion: number
  }
  by_status: BreakdownItem[]
  by_priority: BreakdownItem[]
  by_category: BreakdownItem[]
  over_time: MonthlyPoint[]
  generated_at: string
}

export interface AnalyticsRecommendationsResponse {
  dataset: 'recommendations'
  filters: IntelligenceFilterEcho
  summary: {
    total: number
    pending_review: number
    approved: number
    rejected: number
    in_progress: number
    completed: number
  }
  by_status: BreakdownItem[]
  by_priority: BreakdownItem[]
  by_category: BreakdownItem[]
  over_time: MonthlyPoint[]
  generated_at: string
}
