export type AiStatus = 'pending' | 'processing' | 'completed' | 'failed'
export type AiRiskLevel = 'low' | 'medium' | 'high' | 'critical'
export type AiImageSeverity = 'low' | 'medium' | 'high' | 'critical' | 'unknown'

export interface AiLabels {
  citizen_submitted: string
  ai_findings: string
  verification: string
  risk_disclaimer: string
}

export interface AiTextAnalysis {
  main_issue: string
  issue_category: string
  secondary_issues: string[]
  location_references: string[]
  road_users: string[]
  risk_indicators: string[]
  keywords: string[]
  summary: string
  shared_risk_theme: string
  confidence: number
}

export interface AiImageQuality {
  decodable?: boolean
  width?: number
  height?: number
  mean_luminance?: number
  luminance_std?: number
  p95_luminance?: number
  very_dark?: boolean
  low_contrast?: boolean
}

export interface AiImageFinding {
  detected_issue: string
  description: string
  confidence: number
  estimated_severity: AiImageSeverity
  visual_evidence: string
  limitations: string[]
  additional_evidence_required: boolean
  evidence_id?: string | null
  file_type?: string
  image_index?: number
  model?: string
  image_quality?: AiImageQuality | null
}

export interface AiModelMetadata {
  text_model?: string
  text_provider?: string
  image_model?: string
  image_provider?: string
  embedding_model?: string
  embedding_provider?: string
  similarity_threshold?: number
  location_radius_meters?: number
  image_count?: number
  images_analyzed?: Array<{
    evidence_id?: string
    model?: string
    image_quality?: AiImageQuality | null
    findings_count?: number
  }>
  grouping?: {
    group_id?: string | null
    grouping_confidence?: number | null
    group_created?: boolean
    matched_candidate_count?: number
    related_observation_count?: number
    human_review_required?: boolean
    explanations?: Array<{
      similarity?: number
      theme_similarity?: number | null
      distance_meters?: number | null
      same_road?: boolean
      reason?: string
      added_to_group?: boolean
    }>
  }
  risk_summary?: {
    risk_score?: number
    risk_level?: AiRiskLevel
    confidence?: number
    preliminary?: boolean
  }
  human_review_required?: boolean
  analyzed_at?: string
}

export interface AiSupportingImageFinding {
  evidence_id?: string | null
  detected_issue?: string
  estimated_severity?: AiImageSeverity
  confidence?: number
  visual_evidence?: string
  additional_evidence_required?: boolean
}

export interface AiRiskAssessment {
  id?: string
  complaint_id?: string
  complaint_group_id?: string | null
  risk_score: number | null
  risk_level: AiRiskLevel | null
  explanation: string | null
  confidence: number | null
  missing_information: string[]
  human_review_required: boolean
  preliminary: boolean
  assessment_model: string | null
  assessed_at: string | null
  factors: Record<string, unknown> | null
  supporting_complaint_count: number
  disclaimer: string
  supporting_complaints?: string[]
  supporting_image_findings?: AiSupportingImageFinding[]
  supporting_evidence?: Record<string, unknown>
}

export interface AiGroupRiskSummary {
  max_score: number | null
  average_score: number | null
  highest_level: AiRiskLevel | null
  assessments_count: number
}

export interface AiRelatedGroup {
  id: string
  group_title: string
  group_description: string | null
  road_segment: string | null
  latitude?: number | null
  longitude?: number | null
  shared_risk_theme: string | null
  grouping_confidence: number | null
  grouping_explanation?: string | null
  ai_generated: boolean
  group_status: string | null
  member_count: number
  created_at: string
  updated_at: string
  preliminary: boolean
  labels: AiLabels
  risk_summary?: AiGroupRiskSummary
  own_membership?: {
    complaint_id: string
    relationship_type: string | null
    confidence_score: number | null
    created_at: string | null
    evidence: Record<string, unknown> | null
  }
  members?: Array<{
    complaint_id: string
    relationship_type: string | null
    confidence_score: number | null
    grouping_evidence: Record<string, unknown> | null
    complaint: {
      id: string
      title: string
      category: string
      severity: string
      observation_type: string
      status: string
      road_name: string | null
      latitude: number | null
      longitude: number | null
      created_at: string
    } | null
  }>
}

export interface AiJob {
  id: string
  complaint_id: string
  status: AiStatus
  attempts: number
  error_code: string | null
  error_message: string | null
  started_at: string | null
  completed_at: string | null
  created_at: string
  updated_at: string
}

export interface AiAnalysisPayload {
  status: AiStatus
  text: Partial<AiTextAnalysis>
  image_findings: AiImageFinding[]
  model_metadata: AiModelMetadata
  analyzed_at: string | null
  human_review_required: boolean
  error_code: string | null
  error_message: string | null
}

export interface AiComplaintAnalysisResponse {
  complaint_id: string
  status: AiStatus
  job: AiJob | null
  analysis: AiAnalysisPayload | null
  risk_assessment: AiRiskAssessment | null
  related_group: AiRelatedGroup | null
  labels: AiLabels
  preliminary: boolean
}

export interface AiMyAnalysisItem {
  complaint_id: string
  complaint_title: string
  complaint_status: string
  created_at: string
  status: AiStatus
  error_code: string | null
  summary: string | null
  main_issue: string | null
  issue_category: string | null
  risk: {
    risk_score: number | null
    risk_level: AiRiskLevel | null
    confidence: number | null
    preliminary: boolean
  } | null
  related_group: {
    id: string
    group_title: string
    shared_risk_theme: string | null
    member_count: number
    grouping_confidence: number | null
  } | null
  analyzed_at: string | null
  human_review_required: boolean
}

export interface AiMyAnalysesResponse {
  items: AiMyAnalysisItem[]
  labels: AiLabels
}

export interface AiGroup {
  id: string
  group_title: string
  group_description: string | null
  road_segment: string | null
  latitude?: number | null
  longitude?: number | null
  shared_risk_theme: string | null
  grouping_confidence: number | null
  grouping_explanation?: string | null
  ai_generated: boolean
  group_status: string | null
  member_count: number
  created_at: string
  updated_at: string
  risk_summary?: AiGroupRiskSummary
  preliminary: boolean
  labels: AiLabels
}

export interface AiGroupsResponse {
  groups: AiGroup[]
  count?: number
  labels: AiLabels
}

export interface AiGroupMember {
  complaint_id: string
  relationship_type: string | null
  confidence_score: number | null
  grouping_evidence: Record<string, unknown>
  membership_created_at: string | null
  complaint: {
    id: string
    title: string
    description?: string
    category: string
    severity: string
    observation_type: string
    status: string
    latitude: number | null
    longitude: number | null
    address?: string | null
    road_name: string | null
    observed_at?: string | null
    created_at: string
  } | null
  ai_analysis: {
    status: AiStatus
    text: Partial<AiTextAnalysis>
    image_findings: AiImageFinding[]
    model_metadata: AiModelMetadata
    analyzed_at: string | null
    human_review_required: boolean
  } | null
  risk_assessment: AiRiskAssessment | null
}

export interface AiGroupDetailResponse {
  group: AiGroup
  grouping_explanation: string | null
  members: AiGroupMember[]
  labels: AiLabels
  preliminary: boolean
}

export interface AiAnalysisListItem {
  complaint_id: string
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
  status: AiStatus
  analysis: AiAnalysisPayload | null
  risk_assessment: AiRiskAssessment | null
  related_group: {
    id: string
    group_title: string
    group_description: string | null
    shared_risk_theme: string | null
    road_segment: string | null
    grouping_confidence: number | null
    grouping_explanation: string | null
    member_count: number
    membership_confidence: number | null
  } | null
}

export interface AiAnalysesResponse {
  analyses: AiAnalysisListItem[]
  count: number
  labels: AiLabels
}

export interface AiAdminJob extends AiJob {
  complaint: {
    title: string
    category: string
    severity: string
    status: string
    road_name: string | null
    created_at: string
  } | null
}

export interface AiJobsResponse {
  jobs: AiAdminJob[]
  count: number
}

export interface AiAdminSummary {
  jobs: {
    total: number
    pending: number
    processing: number
    completed: number
    failed: number
    total_attempts: number
    retried_jobs: number
    failure_codes: Record<string, number>
  }
  analyses: {
    total: number
    successful: number
    failed: number
    pending: number
    processing: number
    human_review_required: number
  }
  groups: {
    total_groups: number
    ai_generated_groups: number
    total_memberships: number
    multi_member_groups: number
    average_members_per_group: number
  }
  risk_assessments: {
    total: number
    by_level: Record<AiRiskLevel, number>
    human_review_required: number
    preliminary_only: boolean
  }
  models: {
    text: { provider: string; model: string; configured: boolean }
    image: { provider: string; model: string; configured: boolean }
    embedding: { provider: string; model: string; installed: boolean }
    similarity_threshold: number
    location_radius_meters: number
    service_role_configured: boolean
  }
}
