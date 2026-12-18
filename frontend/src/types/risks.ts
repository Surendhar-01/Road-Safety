import type {
  AiImageFinding,
  AiRiskAssessment,
  AiStatus,
  AiTextAnalysis,
} from './ai'

export type RiskLevel = 'low' | 'medium' | 'high' | 'critical'
export type RoleName = 'citizen' | 'authority' | 'admin'
export type DiscoveryStatus =
  | 'pending_review'
  | 'requires_information'
  | 'investigation_proposed'
  | 'under_investigation'
  | 'authority_verified'
  | 'dismissed'
export type InvestigationStatus =
  | 'pending_review'
  | 'approved'
  | 'in_progress'
  | 'awaiting_evidence'
  | 'completed'
  | 'rejected'
export type EvidenceRequestStatus = 'open' | 'fulfilled' | 'expired' | 'cancelled'
export type EvidenceRequestType =
  | 'photo'
  | 'observation'
  | 'photo_and_observation'
  | 'video'
  | 'audio'
  | 'multiple'
export type SubmissionStatus = 'submitted' | 'under_review' | 'accepted' | 'rejected'
export type NotificationType =
  | 'investigation_status'
  | 'investigation_completed'
  | 'evidence_request'
  | 'evidence_submission'

export interface RiskLabels {
  reported_observations: string
  ai_detected_findings: string
  ai_inferred_risks: string
  authority_verified_findings: string
  disclaimer: string
  preliminary: string
  no_official_decision: string
}

export const DEFAULT_RISK_LABELS: RiskLabels = {
  reported_observations: 'Citizen-reported observations (unverified)',
  ai_detected_findings: 'AI-detected findings from submitted images',
  ai_inferred_risks: 'AI-inferred potential risks (hypotheses, not facts)',
  authority_verified_findings: 'Authority-verified findings',
  disclaimer:
    'AI-generated preliminary risk discovery. It is not a confirmed fact and not an official road-safety decision; authority review is required.',
  preliminary: 'Preliminary AI risk discovery — requires authority review',
  no_official_decision:
    'AI suggests investigations and evidence requests only; authorised authority officers make all official decisions.',
}

export interface DiscoverySupportingComplaint {
  complaint_id: string
  is_own?: boolean
  title: string | null
  description?: string | null
  category: string | null
  severity: string | null
  observation_type?: string | null
  road_name?: string | null
  created_at?: string | null
}

export interface DiscoveryAiFinding {
  complaint_id?: string | null
  evidence_id?: string | null
  detected_issue?: string | null
  description?: string | null
  confidence?: number | null
  estimated_severity?: string | null
  visual_evidence?: string | null
  limitations?: string[]
  additional_evidence_required?: boolean | null
  model?: string | null
  source_type?: string
}

export interface DiscoveryTextFinding {
  complaint_id?: string | null
  main_issue?: string | null
  issue_category?: string | null
  summary?: string | null
  road_users?: string[]
  risk_indicators?: string[]
  confidence?: number | null
  analyzed_at?: string | null
  source_type?: string
}

export interface DiscoveryEvidenceDiscipline {
  reported_observations?: string | DiscoverySupportingComplaint[]
  ai_detected_findings?: string | DiscoveryAiFinding[]
  ai_inferred_risks?: string | Array<Record<string, unknown>> | null
  authority_verified_findings?: Array<Record<string, unknown>> | string[]
}

export interface DiscoveryEvidenceSummary {
  discipline?: DiscoveryEvidenceDiscipline
  preliminary?: boolean
  disclaimer?: string
  evidence_sufficient?: boolean
  model?: string
  analyzed_at?: string
  supporting_complaint_ids?: string[]
  supporting_group_id?: string
  grouping_evidence?: string | null
  human_review_required?: boolean
}

export interface DiscoveryRelatedGroup {
  id: string
  group_title: string | null
  group_description?: string | null
  road_segment: string | null
  shared_risk_theme: string | null
  grouping_confidence?: number | null
  grouping_explanation?: string | null
  member_count: number
  members?: Array<{
    complaint_id: string
    relationship_type: string | null
    confidence_score: number | null
    grouping_evidence: Record<string, unknown>
  }>
  preliminary: boolean
}

export interface RiskDiscoverySummary {
  id: string
  title: string
  description: string | null
  risk_category: string | null
  risk_level: RiskLevel | null
  risk_score: number | null
  confidence: number | null
  location_label: string | null
  latitude: number | null
  longitude: number | null
  complaint_group_id: string
  supporting_complaint_count: number
  missing_information: string[]
  discovery_status: DiscoveryStatus
  investigation_id: string | null
  investigation_status: InvestigationStatus | null
  investigation_status_label: string | null
  model: string | null
  analyzed_at: string | null
  created_at: string
  updated_at: string
  preliminary: boolean
  labels: RiskLabels
}

export interface RiskDiscoveryDetail extends RiskDiscoverySummary {
  supporting_complaints: DiscoverySupportingComplaint[]
  related_group: DiscoveryRelatedGroup
  supporting_ai_findings: DiscoveryAiFinding[]
  text_findings: DiscoveryTextFinding[]
  evidence_summary: DiscoveryEvidenceSummary
  evidence_gaps?: string[]
  relationship_explanation?: string | null
  discovery_explanation?: string | null
  investigation: InvestigationSummary | null
}

export interface InvestigationSummary {
  id: string
  title: string
  investigation_status: InvestigationStatus
  investigation_status_label: string
  priority: RiskLevel
  created_at: string
  updated_at: string
  assigned_authority_id?: string | null
  investigation_reason?: string | null
  missing_information?: string[]
  conclusion?: string | null
  rejection_reason?: string | null
}

export interface EvidenceRequestSuggestion {
  requested_evidence_type: EvidenceRequestType | string
  description: string | null
  target_area_label: string | null
  rationale: string | null
}

export interface InvestigationRiskDiscoverySummary {
  id: string
  title: string
  risk_category: string | null
  risk_level: RiskLevel | null
  risk_score: number | null
  confidence: number | null
  discovery_status: DiscoveryStatus
  location_label: string | null
  latitude: number | null
  longitude: number | null
  supporting_complaint_count: number
  missing_information: string[]
  relationship_explanation: string | null
  discovery_explanation: string | null
  model: string | null
  analyzed_at: string | null
}

export interface Investigation {
  id: string
  title: string
  priority: RiskLevel
  investigation_status: InvestigationStatus
  investigation_status_label: string
  ai_suggested: boolean
  created_at: string
  updated_at: string
  preliminary: boolean
  completed_at?: string | null
  conclusion?: string | null
  complaint_group_id?: string
  risk_discovery_id?: string | null
  assigned_authority_id?: string | null
  investigation_reason?: string | null
  missing_information?: string[]
  supporting_evidence?: Record<string, unknown>
  evidence_request_suggestions?: EvidenceRequestSuggestion[]
  assigned_authority?: { id: string; full_name: string | null; role?: string } | null
  approved_by?: string | null
  approved_at?: string | null
  rejected_by?: string | null
  rejected_at?: string | null
  rejection_reason?: string | null
  started_at?: string | null
  completed_by?: string | null
  last_action_by?: string | null
  last_action_at?: string | null
  risk_discovery?: InvestigationRiskDiscoverySummary
  complaint_group?: {
    id: string
    group_title: string | null
    road_segment: string | null
    shared_risk_theme: string | null
    grouping_confidence: number | null
    group_status: string | null
  }
  evidence_request_count?: number
  submission_count?: number
  labels?: RiskLabels
}

export interface EvidenceSubmission {
  id: string
  evidence_request_id: string
  investigation_id: string
  observation: string | null
  file_type: string | null
  has_photo: boolean
  latitude: number | null
  longitude: number | null
  status: SubmissionStatus
  review_notes?: string | null
  reviewed_at?: string | null
  created_at: string
  updated_at?: string | null
  submitted_by?: string | null
  storage_path?: string | null
  signed_url?: string | null
  consent_given?: boolean
}

export interface EvidenceRequest {
  id: string
  investigation_id: string
  requested_evidence_type: EvidenceRequestType | string
  requested_evidence_type_label: string
  request_description: string
  target_area_label: string | null
  target_area_latitude: number | null
  target_area_longitude: number | null
  request_status: EvidenceRequestStatus
  is_expired: boolean
  created_at: string
  published_at: string | null
  expires_at: string | null
  updated_at: string | null
  submission_count: number
  my_submissions: EvidenceSubmission[]
  investigation_title?: string | null
  requested_by?: string | null
  requested_by_name?: string | null
  fulfilled_at?: string | null
  cancelled_at?: string | null
  investigation?: {
    id: string
    title: string | null
    investigation_status: InvestigationStatus
    priority: RiskLevel
  }
  submissions?: EvidenceSubmission[]
}

export interface InvestigationAction {
  id: string
  action: string
  reason: string | null
  details: Record<string, unknown>
  created_at: string
  actor: { id: string | null; full_name: string | null; email?: string | null; role: string } | null
}

export interface ComplaintGroupMemberDetail {
  complaint_id: string
  relationship_type: string | null
  confidence_score: number | null
  grouping_evidence: Record<string, unknown>
  membership_created_at?: string | null
  complaint: {
    id: string
    title: string
    description: string
    category: string
    severity: string
    observation_type: string
    status: string
    latitude: number | null
    longitude: number | null
    address: string | null
    road_name: string | null
    observed_at: string | null
    created_at: string
  } | null
  ai_analysis: {
    status: AiStatus
    text: Partial<AiTextAnalysis>
    image_findings: AiImageFinding[]
    model_metadata: Record<string, unknown>
    analyzed_at: string | null
    human_review_required?: boolean
  } | null
  risk_assessment: AiRiskAssessment | null
}

export interface ComplaintGroupDetail {
  id: string
  group_title: string | null
  group_description: string | null
  road_segment: string | null
  latitude: number | null
  longitude: number | null
  shared_risk_theme: string | null
  grouping_confidence: number | null
  grouping_explanation: string | null
  group_status: string | null
  created_at: string
  updated_at: string
  members: ComplaintGroupMemberDetail[]
}

export interface InvestigationDetailResponse {
  investigation: Investigation
  risk_discovery: RiskDiscoveryDetail | null
  complaint_group?: ComplaintGroupDetail | null
  evidence_requests: EvidenceRequest[]
  submissions: EvidenceSubmission[]
  actions?: InvestigationAction[]
  labels: RiskLabels
}

export interface InvestigationMonitoringResponse {
  discoveries: {
    total: number
    by_status: Record<DiscoveryStatus, number>
    by_category: Record<string, number>
  }
  investigations: {
    total: number
    by_status: Record<InvestigationStatus, number>
    by_priority: Record<RiskLevel, number>
    unresolved_high_priority_count: number
  }
  evidence_requests: {
    total: number
    by_status: Record<EvidenceRequestStatus, number>
  }
  evidence_submissions: {
    total: number
    by_status: Record<SubmissionStatus, number>
  }
  unresolved_high_priority: Investigation[]
  recent_actions: Array<{
    id: string
    investigation_id: string
    action: string
    reason: string | null
    details: Record<string, unknown>
    created_at: string
    actor: { id: string | null; full_name: string | null; role: string } | null
  }>
  authority_activity: Array<{
    actor_id: string | null
    actor_name: string | null
    actor_role: string | null
    action_count: number
    last_action_at: string | null
    actions: Record<string, number>
  }>
  read_only: boolean
  labels: RiskLabels
}

export interface RiskDiscoverResponse {
  risk: RiskDiscoveryDetail
  created: boolean
  already_exists: boolean
  labels: RiskLabels
}

export interface RiskListResponse {
  risks: RiskDiscoverySummary[]
  count: number
  labels: RiskLabels
}

export interface RiskDetailResponse {
  risk: RiskDiscoveryDetail
  labels: RiskLabels
}

export interface InvestigationListResponse {
  investigations: Investigation[]
  count: number
  labels: RiskLabels
}

export interface InvestigationMutationResponse {
  investigation: Investigation
  labels: RiskLabels
}

export interface EvidenceRequestListResponse {
  evidence_requests: EvidenceRequest[]
  count: number
  labels: RiskLabels
}

export interface EvidenceRequestDetailResponse {
  evidence_request: EvidenceRequest
  submissions?: EvidenceSubmission[]
  labels: RiskLabels
}

export interface EvidenceRequestCreateResponse {
  evidence_request: EvidenceRequest
  labels: RiskLabels
}

export interface EvidenceSubmitResponse {
  submission: EvidenceSubmission
  request: EvidenceRequest
  labels: RiskLabels
}

export interface SubmissionReviewResponse {
  submission: EvidenceSubmission
  labels: RiskLabels
}

export interface AppNotification {
  id: string
  user_id: string
  notification_type: NotificationType
  title: string
  message: string
  related_investigation_id: string | null
  related_evidence_request_id: string | null
  related_risk_discovery_id: string | null
  is_read: boolean
  read_at: string | null
  created_at: string
}

export interface NotificationListResponse {
  notifications: AppNotification[]
  count: number
  unread_count: number
}

export interface ApprovedAuthorityOfficer {
  id: string
  full_name: string | null
  email: string | null
}
