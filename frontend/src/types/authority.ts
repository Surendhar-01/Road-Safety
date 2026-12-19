export type AuthorityStatus = 'pending_approval' | 'active' | 'suspended' | 'rejected'

export const AUTHORITY_TYPES = [
  'Municipal Corporation',
  'Traffic Police',
  'Highway Authority',
  'Public Works Department',
  'Local Road Safety Department',
  'Other',
] as const

export interface Authority {
  id: string
  profile_id: string
  full_name: string | null
  email: string | null
  phone_number: string | null
  profile_image_url: string | null
  employee_id: string | null
  department: string | null
  designation: string | null
  authority_type: string
  state: string | null
  district: string | null
  city: string | null
  office_address: string | null
  approval_status: AuthorityStatus
  last_login_at: string | null
  created_at: string
  updated_at: string
  profile_created_at: string | null
  profile_updated_at: string | null
}

export interface AuthorityStatistics {
  total_authorities: number
  active_authorities: number
  pending_authorities: number
  suspended_authorities: number
  rejected_authorities: number
}

export interface AuthorityListResponse {
  authorities: Authority[]
  count: number
  offset: number
  limit: number
}

export interface AuthorityActivity {
  id: string
  actor_profile_id: string | null
  action: string
  description: string
  previous_value: unknown
  new_value: unknown
  created_at: string
}

export interface AuthorityFormValues {
  full_name: string
  email: string
  phone_number: string
  department: string
  designation: string
  employee_id: string | null
  state: string
  district: string
  city: string
  office_address: string
  authority_type: string
  account_status: 'pending_approval' | 'active'
}
